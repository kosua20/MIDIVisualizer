#include "Upright.h"
#include <lodepng/lodepng.h>
#include <glm/gtc/matrix_transform.hpp>
#include <algorithm>
#include <functional>
#include <cmath>
#include <cstring>
#include <fstream>
#include <iterator>

// Tuning of the per-note simulation (the reference is mechanism/anim/upright_ref.py, step_dyn).
// Every contact is a felt: a spring and a damper, given as natural frequency (rad/s) and damping ratio.
static const float kTau = 6.2831853f;
static const float kWippenGravity = 90.0f; ///< rad/s^2, wippen falling back onto the capstan.
static const float kWippenBounce = 0.3f; ///< Share of the speed the wippen keeps when it lands on the capstan.
static const float kHammerReturn = 30.0f; ///< rad/s^2, butt spring and gravity.
static const glm::vec2 kJackFelt(kTau * 60.0f, 1.0f); ///< The hammer falling back on the jack does not bounce off it.
static const glm::vec2 kStringFelt(kTau * 260.0f, 0.1f);
// The hammer is on the string ~2 ms, between two frames: it is drawn held on the string after each strike,
// then eased back to where the simulation has it. The simulation itself is not changed.
static const float kStrikeHold = 0.03f; ///< s, drawn on the string (2 frames at 60 fps).
static const float kStrikeRelease = 0.05f; ///< s, then back to the simulated angle.
static const glm::vec2 kCushionFelt(kTau * 30.0f, 1.5f); ///< Hammer rail felt: soft, the hammer does not bounce off it.
static const glm::vec2 kBackcheckFelt(kTau * 25.0f, 1.2f);
static const glm::vec2 kJackSpring(kTau * 18.0f, 0.35f);
static const float kKeyGlow = 0.9f; ///< Light inside a key pressed to the bottom.
// Fixed camera of the upright action (owner's values, 24.11.2026; 22.11: up 4, pitch 55, distance 50).
static const glm::vec3 kActionTarget(0.5f, 10.0f, 13.72f); ///< Look-at point: x as a fraction of the keyboard, y up, z back.
static const float kActionPitch = 20.0f; ///< Below the horizon, degrees.
static const float kActionYaw = 0.0f;
static const float kActionDistance = 60.0f; ///< From the look-at point, white key widths.
static const float kActionFov = 35.0f; ///< Vertical field of view, degrees.
static const float kStripHeight = 1.5f; ///< LED strip above the keys: height above the white keys, white key widths.
static const float kStripBack = 0.8f; ///< and how far in front of the back end of the visible keys.
static const float kLightNear = 0.5f; ///< Planes of the shadow map of the bulb.
static const float kLightFar = 120.0f;
static const float kStripMapRange = 40.0f; ///< Largest distance to the LED strip in its shadow map.
static const float kPedalTime = 0.04f; ///< s, the damper lift rod following the sustain pedal.
static const int kMaxInstances = 128;

namespace {

bool isMinorNote(int n){
	const int pc = n % 12;
	return pc == 1 || pc == 3 || pc == 6 || pc == 8 || pc == 10;
}

/// Little-endian reader over the whole file.
struct Reader {
	const std::vector<char> & data;
	size_t offset = 0;
	bool ok = true;
	explicit Reader(const std::vector<char> & d) : data(d) {}
	template<typename T> T get(){
		T v{};
		if(offset + sizeof(T) > data.size()){ ok = false; return v; }
		std::memcpy(&v, data.data() + offset, sizeof(T));
		offset += sizeof(T);
		return v;
	}
	glm::vec2 vec2(){ const float a = get<float>(); const float b = get<float>(); return {a, b}; }
	std::vector<float> floats(size_t count){
		std::vector<float> v(count, 0.0f);
		if(offset + count * sizeof(float) > data.size()){ ok = false; return v; }
		std::memcpy(v.data(), data.data() + offset, count * sizeof(float));
		offset += count * sizeof(float);
		return v;
	}
};

}

namespace {

/// A depth-only render target sampled as a texture (shadow maps).
void createDepthTarget(GLuint & texture, GLuint & framebuffer, int width, int height){
	glGenTextures(1, &texture);
	glBindTexture(GL_TEXTURE_2D, texture);
	glTexImage2D(GL_TEXTURE_2D, 0, GL_DEPTH_COMPONENT32F, width, height, 0, GL_DEPTH_COMPONENT, GL_FLOAT, nullptr);
	glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
	glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
	glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
	glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
	glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_COMPARE_MODE, GL_NONE);
	glBindTexture(GL_TEXTURE_2D, 0);

	glGenFramebuffers(1, &framebuffer);
	glBindFramebuffer(GL_FRAMEBUFFER, framebuffer);
	glFramebufferTexture2D(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT, GL_TEXTURE_2D, texture, 0);
	glDrawBuffer(GL_NONE);
	glReadBuffer(GL_NONE);
	glBindFramebuffer(GL_FRAMEBUFFER, 0);
}

void deleteDepthTarget(GLuint & texture, GLuint & framebuffer){
	if(framebuffer){
		glDeleteFramebuffers(1, &framebuffer);
		framebuffer = 0;
	}
	if(texture){
		glDeleteTextures(1, &texture);
		texture = 0;
	}
}

}

/// Perspective shadow map from a point light, looking along dir, its field of view fitted to the corners of the boxes
/// of the meshes that this map shades (use: true for a point it shades), so that its resolution goes to them.
/// Corners further than 75 degrees off the axis widen it no more (the shader then falls back on the other map, or on
/// no shadow); at most 80 degrees on each side. Depth planes kLightNear/Far.
static glm::mat4 fittedLightViewProj(const glm::vec3 & eye, const glm::vec3 & dir, const glm::vec3 & up,
									 const std::vector<std::pair<glm::vec3, glm::vec3>> & boxes, const std::function<bool(const glm::vec3 &)> & use){
	const glm::mat4 view = glm::lookAt(eye, eye + dir, up);
	const float maxTan = std::tan(glm::radians(80.0f));
	const float fitTan = std::tan(glm::radians(75.0f));
	glm::vec2 minTan(fitTan), maxTanXY(-fitTan);
	bool any = false;
	for(const auto & box : boxes){
		for(int i = 0; i < 8; ++i){
			const glm::vec3 c((i & 1) ? box.second.x : box.first.x, (i & 2) ? box.second.y : box.first.y, (i & 4) ? box.second.z : box.first.z);
			if(!use(c)){
				continue;
			}
			const glm::vec4 v = view * glm::vec4(c, 1.0f);
			const float depth = -v.z;
			if(depth <= kLightNear){
				continue;
			}
			const glm::vec2 t = glm::clamp(glm::vec2(v.x, v.y) / depth, -fitTan, fitTan);
			minTan = glm::min(minTan, t);
			maxTanXY = glm::max(maxTanXY, t);
			any = true;
		}
	}
	if(!any){
		minTan = glm::vec2(-1.0f);
		maxTanXY = glm::vec2(1.0f);
	}
	// A small margin for the lookup offsets and the soft edges.
	const glm::vec2 margin = 0.02f * (maxTanXY - minTan) + 0.01f;
	minTan = glm::clamp(minTan - margin, -maxTan, maxTan);
	maxTanXY = glm::clamp(maxTanXY + margin, -maxTan, maxTan);
	maxTanXY = glm::max(maxTanXY, minTan + 0.01f);
	const float n = kLightNear;
	return glm::frustum(minTan.x * n, maxTanXY.x * n, minTan.y * n, maxTanXY.y * n, n, kLightFar) * view;
}

void Upright::setup(){
	_program.init("upright_vert", "upright_frag");
	_stripProgram.init("upright_strip_vert", "upright_strip_frag");
	createDepthTarget(_shadowTexture, _shadowFramebuffer, _shadowSize, _shadowSize);
	createDepthTarget(_shadowBackTexture, _shadowBackFramebuffer, _shadowSize, _shadowSize);
	createDepthTarget(_stripTexture, _stripFramebuffer, _stripSize.x, _stripSize.y);
	checkGLError();
	_ready = true;
}

bool Upright::load(const std::string & path){
	// Free the previous model.
	for(Mesh & mesh : _meshes){
		glDeleteBuffers(1, &mesh.vbo);
		glDeleteVertexArrays(1, &mesh.vao);
	}
	_meshes.clear();
	_materials.clear();
	for(Texture & tex : _textures){
		glDeleteTextures(1, &tex.color);
		glDeleteTextures(1, &tex.normal);
	}
	_textures.clear();
	_error.clear();
	_notes = {};
	_prevTravel = {};
	if(path.empty()){
		return true;
	}
	std::ifstream file(path, std::ios::binary);
	if(!file.is_open()){
		_error = "Can't open " + path;
		return false;
	}
	std::vector<char> data((std::istreambuf_iterator<char>(file)), std::istreambuf_iterator<char>());
	if(data.size() < 8 || std::memcmp(data.data(), "UPRT", 4) != 0){
		_error = "Not an upright piano file (.piano)";
		return false;
	}
	Reader r(data);
	r.offset = 4;
	const uint32_t version = r.get<uint32_t>();
	if(version != 3 && version != 4){
		_error = "Unsupported .piano version " + std::to_string(version);
		return false;
	}
	_phiMax = r.get<float>();
	_chiString = r.get<float>();
	_chiSetoff = r.get<float>();
	_keyPivot = r.vec2();
	_wippenPivot = r.vec2();
	_jackPivot = r.vec2();
	_hammerPivot = r.vec2();
	_springBase = r.vec2();
	_springTop = r.vec2();
	_stringZ = r.get<float>();
	_stringBottom = r.get<float>();
	_stringTop = r.get<float>();
	_visibleEnd = r.get<float>();
	_railMargin = r.get<float>();
	for(float & t : _tailOffset){
		t = r.get<float>();
	}
	_phiMaxBlack = r.get<float>();
	_keyPivotBlack = r.vec2();
	_damperPivot = r.vec2();
	const uint32_t phiCount = r.get<uint32_t>();
	_psi = r.floats(phiCount);
	_push = r.floats(phiCount);
	_catch = r.floats(phiCount);
	_psiBlack = r.floats(phiCount);
	_damper = r.floats(phiCount);
	_escapeRows = int(r.get<uint32_t>());
	_escapeCols = int(r.get<uint32_t>());
	_escape = r.floats(size_t(_escapeRows) * size_t(_escapeCols));
	const uint32_t materialCount = r.get<uint32_t>();
	for(uint32_t i = 0; i < materialCount && r.ok; ++i){
		Material m;
		m.color.r = r.get<float>();
		m.color.g = r.get<float>();
		m.color.b = r.get<float>();
		m.specular = r.get<float>();
		m.gloss = r.get<float>();
		if(version >= 4){
			m.texture = r.get<int32_t>();
			m.contrast = r.get<float>();
			m.normalStrength = r.get<float>();
		}
		_materials.push_back(m);
	}
	if(version >= 4){
		// Textures: mean brightness, then the color (brightness) and normal maps as PNG, first row at the bottom.
		const uint32_t textureCount = r.get<uint32_t>();
		for(uint32_t i = 0; i < textureCount && r.ok; ++i){
			Texture tex;
			tex.mean = r.get<float>();
			for(int k = 0; k < 2 && r.ok; ++k){
				const uint32_t size = r.get<uint32_t>();
				if(r.offset + size > data.size()){
					r.ok = false;
					break;
				}
				std::vector<unsigned char> pixels;
				unsigned int w = 0, h = 0;
				if(lodepng::decode(pixels, w, h, reinterpret_cast<const unsigned char*>(data.data() + r.offset), size, LCT_RGBA, 8) != 0){
					r.ok = false;
					break;
				}
				r.offset += size;
				GLuint id = 0;
				glGenTextures(1, &id);
				glBindTexture(GL_TEXTURE_2D, id);
				glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, GLsizei(w), GLsizei(h), 0, GL_RGBA, GL_UNSIGNED_BYTE, pixels.data());
				glGenerateMipmap(GL_TEXTURE_2D);
				glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR);
				glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
				glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_REPEAT);
				glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_REPEAT);
				glBindTexture(GL_TEXTURE_2D, 0);
				(k == 0 ? tex.color : tex.normal) = id;
			}
			_textures.push_back(tex);
		}
		for(Material & m : _materials){
			if(m.texture >= int(_textures.size())){
				m.texture = -1;
			}
		}
	}
	const uint32_t meshCount = r.get<uint32_t>();
	for(uint32_t i = 0; i < meshCount && r.ok; ++i){
		Mesh mesh;
		mesh.group = int(r.get<uint32_t>());
		mesh.front = r.get<uint32_t>() != 0;
		mesh.mask = r.get<uint32_t>();
		mesh.material = int(r.get<uint32_t>());
		mesh.minNote = int(r.get<uint32_t>());
		mesh.maxNote = int(r.get<uint32_t>());
		const uint32_t vertexCount = r.get<uint32_t>();
		// v4: textured meshes also have (u, v, tangent xyz, handedness) per vertex.
		mesh.uv = version >= 4 && r.get<uint32_t>() != 0;
		const size_t stride = mesh.uv ? 12 : 6;
		const std::vector<float> vertices = r.floats(size_t(vertexCount) * stride);
		if(!r.ok || mesh.material >= int(_materials.size())){
			break;
		}
		mesh.count = GLsizei(vertexCount);
		// Its box around the anchor of a note.
		mesh.boxMin = glm::vec3(1e9f);
		mesh.boxMax = glm::vec3(-1e9f);
		for(size_t k = 0; k + 2 < vertices.size(); k += stride){
			const glm::vec3 p(vertices[k], vertices[k + 1], vertices[k + 2]);
			mesh.boxMin = glm::min(mesh.boxMin, p);
			mesh.boxMax = glm::max(mesh.boxMax, p);
		}
		glGenVertexArrays(1, &mesh.vao);
		glBindVertexArray(mesh.vao);
		glGenBuffers(1, &mesh.vbo);
		glBindBuffer(GL_ARRAY_BUFFER, mesh.vbo);
		glBufferData(GL_ARRAY_BUFFER, sizeof(float) * vertices.size(), vertices.data(), GL_STATIC_DRAW);
		glEnableVertexAttribArray(0);
		const GLsizei bytes = GLsizei(stride * sizeof(float));
		glVertexAttribPointer(0, 3, GL_FLOAT, GL_FALSE, bytes, (void*)0);
		glEnableVertexAttribArray(1);
		glVertexAttribPointer(1, 3, GL_FLOAT, GL_FALSE, bytes, (void*)(3 * sizeof(float)));
		if(mesh.uv){
			glEnableVertexAttribArray(2);
			glVertexAttribPointer(2, 2, GL_FLOAT, GL_FALSE, bytes, (void*)(6 * sizeof(float)));
			glEnableVertexAttribArray(3);
			glVertexAttribPointer(3, 4, GL_FLOAT, GL_FALSE, bytes, (void*)(8 * sizeof(float)));
		}
		glBindVertexArray(0);
		_meshes.push_back(mesh);
	}
	if(!r.ok || phiCount < 2 || _escapeRows < 2 || _escapeCols < 2 || _meshes.size() != meshCount){
		_error = "Truncated or damaged .piano file";
		load("");
		_error = "Truncated or damaged .piano file";
		return false;
	}
	checkGLError();
	return true;
}

float Upright::table(const std::vector<float> & t, float phi) const {
	const float x = glm::clamp(phi / _phiMax, 0.0f, 1.0f) * float(t.size() - 1);
	const int i = std::min(int(x), int(t.size()) - 2);
	const float f = x - float(i);
	return t[i] * (1.0f - f) + t[i + 1] * f;
}

float Upright::lerpTable(const std::vector<float> & t, float x01){
	const float x = glm::clamp(x01, 0.0f, 1.0f) * float(t.size() - 1);
	const int i = std::min(int(x), int(t.size()) - 2);
	const float f = x - float(i);
	return t[i] * (1.0f - f) + t[i + 1] * f;
}

float Upright::escape(float phi, float chi) const {
	const float x = glm::clamp(phi / _phiMax, 0.0f, 1.0f) * float(_escapeRows - 1);
	const int i = std::min(int(x), _escapeRows - 2);
	const float fx = x - float(i);
	const float y = glm::clamp((chi - _chiString) / (0.0f - _chiString), 0.0f, 1.0f) * float(_escapeCols - 1);
	const int j = std::min(int(y), _escapeCols - 2);
	const float fy = y - float(j);
	auto e = [this](int a, int b){ return _escape[a * _escapeCols + b]; };
	const float lo = e(i, j) * (1.0f - fx) + e(i + 1, j) * fx;
	const float hi = e(i, j + 1) * (1.0f - fx) + e(i + 1, j + 1) * fx;
	return lo * (1.0f - fy) + hi * fy;
}

float Upright::phiOfPsi(float psi) const {
	// Key angle that puts the wippen at psi: the tables are indexed by the key angle.
	const int n = int(_psi.size());
	if(psi >= _psi[0]){
		return 0.0f;
	}
	for(int i = 0; i < n - 1; ++i){
		const float a = _psi[i];
		const float b = _psi[i + 1];
		if((a - psi) * (b - psi) <= 0.0f && a != b){
			return (float(i) + (psi - a) / (b - a)) / float(n - 1) * _phiMax;
		}
	}
	return _phiMax;
}

/// Felt contact at 'rest': pushes towards side (+1 or -1) when the part goes past it, as an angular acceleration.
static float felt(float x, float v, float rest, const glm::vec2 & wz, float side){
	const float pen = (rest - x) * side;
	if(pen <= 0.0f){
		return 0.0f;
	}
	const float w = wz.x;
	const float damping = (v * side < 0.0f) ? 1.0f : 0.3f; // Softer while the felt pushes back.
	return side * (w * w * pen) - 2.0f * wz.y * w * v * damping;
}

void Upright::step(NoteState & s, float travel, float h, bool black) const {
	// Black keys turn about their own pin, with the same capstan lift: their own table of the wippen angle.
	// Everything after the wippen is indexed by the white key angle that gives the same wippen angle.
	const float phiKey = travel * (black ? _phiMaxBlack : _phiMax);
	const float target = black ? lerpTable(_psiBlack, travel) : table(_psi, phiKey);
	// Wippen: carried by the capstan while it pushes; when the key drops faster than the wippen falls,
	// it falls under its weight, lands on the capstan felt and bounces a little.
	const float targetVel = s.hasPrevTarget ? (target - s.prevTarget) / h : 0.0f;
	if(s.psi >= target - 1e-7f){
		s.psiVel = targetVel;
		s.psi = target;
	} else {
		s.psiVel += kWippenGravity * h;
		s.psi += s.psiVel * h;
		if(s.psi >= target){
			const float landing = s.psiVel - targetVel;
			s.psi = target;
			s.psiVel = targetVel - landing * kWippenBounce;
			if(s.psiVel < targetVel - 1e-6f){
				s.psi = target + s.psiVel * h;
			}
		}
	}
	s.prevTarget = target;
	s.hasPrevTarget = true;
	if(s.psi > 0.0f){
		s.psi = 0.0f;
		s.psiVel = std::min(s.psiVel, 0.0f);
	}
	const float phi = s.psi < -1e-6f ? std::max(0.0f, phiOfPsi(s.psi)) : 0.0f;
	const float push = table(_push, phi);
	const float catchAngle = table(_catch, phi);
	// Damper: on the spoon while it is lifted, its spring brings it back as the wippen goes down.
	s.damper = table(_damper, phi);
	// Set-off: the jack lets the hammer go.
	if(!s.escaped && push <= _chiSetoff + 1e-4f && travel > 0.3f){
		s.escaped = true;
	}
	// Hammer: thrown by the jack, bounces on the string, caught by the backcheck, back on the rest rail.
	float acc = kHammerReturn;
	if(!s.escaped){
		acc += felt(s.chi, s.omega, push, kJackFelt, -1.0f);
	}
	acc += felt(s.chi, s.omega, _chiString, kStringFelt, 1.0f);
	acc += felt(s.chi, s.omega, 0.0f, kCushionFelt, -1.0f);
	const float catchVel = s.hasPrevCatch ? (catchAngle - s.prevCatch) / h : 0.0f;
	s.prevCatch = catchAngle;
	s.hasPrevCatch = true;
	bool behind = false;
	// Armed as soon as the hammer comes back after the set-off (from the string, or short of it on a very soft
	// note): the backcheck catches it, even if the key reaches the bottom after the hammer came back.
	if(s.escaped && s.omega > 0.0f){
		s.armed = true;
	}
	if(s.escaped && catchAngle < 0.0f){
		if(s.chi < catchAngle - 0.01f){
			s.armed = true;
		}
		if(s.armed){
			acc += felt(s.chi, s.omega, catchAngle, kBackcheckFelt, -1.0f);
			behind = s.chi > catchAngle;
		}
	}
	s.omega += acc * h;
	s.chi += s.omega * h;
	s.strikeAge = s.chi <= _chiString ? 0.0f : s.strikeAge + h;
	// The backcheck coming up behind a hammer that is already back (soft notes: the key reaches the bottom
	// after the hammer bounced) carries it, held against it: it must not throw it at the string again.
	if(behind && catchVel < 0.0f && s.chi > catchAngle){
		s.chi = catchAngle;
		s.omega = 0.0f;
	}
	// Jack: its spring brings it back under the butt, never into it.
	const float need = s.escaped ? escape(phi, s.chi) : 0.0f;
	s.zetaVel += (kJackSpring.x * kJackSpring.x * (need - s.zeta) - 2.0f * kJackSpring.y * kJackSpring.x * s.zetaVel) * h;
	s.zeta += s.zetaVel * h;
	if(s.zeta < need){
		s.zeta = need;
		s.zetaVel = std::max(s.zetaVel, 0.0f);
	}
	if(s.zeta < 0.0f){
		s.zeta = 0.0f;
		s.zetaVel = std::max(s.zetaVel, 0.0f);
	}
	// The jack gets back under the butt only once it is not ahead of the hammer (else it would throw it again),
	// and only while the key is not going down.
	const bool rising = travel <= s.lastTravel + 1e-7f;
	s.lastTravel = travel;
	if(s.escaped && need <= 1e-4f && push >= s.chi - 0.02f && travel < 0.6f && rising){
		s.escaped = false;
		s.armed = false;
	}
	s.phi = phiKey;
	s.travel = travel;
}

void Upright::update(const std::array<float, 128> & travel, float pedal, float dt, bool snap){
	if(!loaded()){
		return;
	}
	// Sustain pedal: the lift rod pushes all the damper levers at once (it follows the pedal in ~40 ms).
	pedal = glm::clamp(pedal, 0.0f, 1.0f);
	_pedal = snap ? pedal : _pedal + (pedal - _pedal) * (1.0f - std::exp(-dt / kPedalTime));
	if(snap){
		// Paused or seeking: the steady state of each key, pressed (hammer caught) or at rest.
		for(size_t k = 0; k < _notes.size(); ++k){
			NoteState & s = _notes[k];
			s = NoteState();
			const bool black = isMinorNote(int(k));
			const float t = glm::clamp(travel[k], 0.0f, 1.0f);
			s.phi = t * (black ? _phiMaxBlack : _phiMax);
			s.travel = t;
			s.psi = black ? lerpTable(_psiBlack, t) : table(_psi, s.phi);
			// Tables after the wippen are indexed by the white key angle.
			const float phi = black ? std::max(0.0f, phiOfPsi(s.psi)) : s.phi;
			s.damper = table(_damper, phi);
			s.prevTarget = s.psi;
			s.hasPrevTarget = true;
			s.lastTravel = t;
			_prevTravel[k] = t;
			const float push = table(_push, phi);
			if(travel[k] > 0.5f){
				const float c = table(_catch, phi);
				s.escaped = true;
				s.armed = c < 0.0f;
				s.chi = s.armed ? c : 0.0f;
				s.zeta = escape(phi, s.chi);
			} else {
				s.chi = std::min(0.0f, push);
			}
		}
		return;
	}
	const int substeps = std::max(1, int(std::ceil(dt / 0.001f)));
	const float h = dt / float(substeps);
	for(size_t k = 0; k < _notes.size(); ++k){
		const float t = glm::clamp(travel[k], -0.2f, 1.2f);
		// Keys at rest with nothing moving: skip the substeps.
		NoteState & s = _notes[k];
		if(std::abs(t) < 1e-4f && std::abs(s.chi) < 1e-5f && std::abs(s.omega) < 1e-3f && s.zeta < 1e-5f && std::abs(s.psi) < 1e-6f && !s.escaped){
			s = NoteState();
			s.hasPrevTarget = true;
			_prevTravel[k] = t;
			continue;
		}
		// The key travel is given once per frame: spread it over the substeps, so that the action moves smoothly
		// (a jump of the key at each frame made the wippen and the backcheck jerk, and threw the hammers).
		const float t0 = _prevTravel[k];
		_prevTravel[k] = t;
		for(int i = 0; i < substeps; ++i){
			step(s, t0 + (t - t0) * float(i + 1) / float(substeps), h, isMinorNote(int(k)));
		}
	}
}

float Upright::drawnChi(const NoteState & s) const {
	// Held on the string after a strike, so that it is seen: the contact is shorter than a frame.
	const float chi = std::max(s.chi, _chiString);
	const float t = glm::clamp((s.strikeAge - kStrikeHold) / kStrikeRelease, 0.0f, 1.0f);
	const float w = t * t * (3.0f - 2.0f * t);
	return _chiString + (chi - _chiString) * w;
}

glm::mat4 Upright::about(const glm::vec2 & pivot, float angle) const {
	// Pivots are (y, z); model angles turn +z (back) towards +y (up), i.e. -angle around +x.
	glm::mat4 m = glm::translate(glm::mat4(1.0f), glm::vec3(0.0f, pivot.x, pivot.y));
	m = glm::rotate(m, -angle, glm::vec3(1.0f, 0.0f, 0.0f));
	return glm::translate(m, glm::vec3(0.0f, -pivot.x, -pivot.y));
}

void Upright::instances(const Mesh & mesh, const std::array<float, 128> & anchor, const std::vector<int> & notes, float railLeft, float railRight, std::vector<glm::mat4> & mats, std::vector<glm::vec3> & tints, std::vector<glm::vec3> & glows) const {
	mats.clear();
	tints.clear();
	glows.clear();
	if(mesh.group == RAIL){
		glm::mat4 m = glm::translate(glm::mat4(1.0f), glm::vec3(railLeft, 0.0f, 0.0f));
		mats.push_back(glm::scale(m, glm::vec3(railRight - railLeft, 1.0f, 1.0f)));
		tints.emplace_back(1.0f);
		glows.emplace_back(0.0f);
		return;
	}
	// Bass strings are copper wound: tint of the steel material.
	const glm::vec3 copper = glm::vec3(0.72f, 0.42f, 0.24f) / glm::vec3(0.62f, 0.63f, 0.66f);
	for(int n : notes){
		if(((mesh.mask >> (n % 12)) & 1u) == 0 || n < mesh.minNote || n > mesh.maxNote){
			continue;
		}
		const NoteState & s = _notes[n];
		const glm::mat4 a = glm::translate(glm::mat4(1.0f), glm::vec3(anchor[n], 0.0f, 0.0f));
		glm::vec3 tint(1.0f);
		switch(mesh.group){
			case KEY:
			case CAPSTAN:
				mats.push_back(a * about(isMinorNote(n) ? _keyPivotBlack : _keyPivot, s.phi));
				break;
			case DAMPER: {
				// Off the string by its key (the spoon) or by the pedal (the lift rod), whichever lifts it more.
				const float rod = _pedal * (_damper.empty() ? 0.0f : _damper.back());
				mats.push_back(a * about(_damperPivot, std::abs(rod) > std::abs(s.damper) ? rod : s.damper));
				break;
			}
			case WIPPEN:
				mats.push_back(a * about(_wippenPivot, s.psi));
				break;
			case JACK:
				mats.push_back(a * about(_wippenPivot, s.psi) * about(_jackPivot, s.zeta));
				break;
			case HAMMER:
				mats.push_back(a * about(_hammerPivot, drawnChi(s)));
				break;
			case SPRING: {
				// Unit helix along +y, stretched between its seat on the wippen and the toe of the jack.
				const glm::mat4 w = about(_wippenPivot, s.psi);
				const glm::vec4 b = w * glm::vec4(0.0f, _springBase.x, _springBase.y, 1.0f);
				const glm::vec4 t = w * about(_jackPivot, s.zeta) * glm::vec4(0.0f, _springTop.x, _springTop.y, 1.0f);
				const glm::vec2 d(t.y - b.y, t.z - b.z);
				const float len = glm::length(d);
				glm::mat4 m = glm::translate(a, glm::vec3(0.0f, b.y, b.z));
				m = glm::rotate(m, std::atan2(d.y, d.x), glm::vec3(1.0f, 0.0f, 0.0f));
				mats.push_back(glm::scale(m, glm::vec3(1.0f, len, 1.0f)));
				break;
			}
			case STRING: {
				const float f = float(n - 21) / 87.0f;
				const float radius = 3.2f * std::pow(0.6f / 3.2f, f) / 35.0f;
				glm::mat4 m = glm::translate(a, glm::vec3(0.0f, _stringBottom, _stringZ));
				mats.push_back(glm::scale(m, glm::vec3(radius, _stringTop - _stringBottom, radius)));
				if(n < 51){
					tint = copper;
				}
				break;
			}
			default:
				mats.push_back(a);
				break;
		}
		tints.push_back(tint);
		// The visible part of the keys is lit from the inside by the note, as deep as the key is pressed.
		const float pressed = (mesh.group == KEY && mesh.front) ? glm::clamp(s.travel, 0.0f, 1.0f) : 0.0f;
		glows.push_back(_noteColors[n] * (kKeyGlow * pressed));
	}
}

void Upright::drawDepth(ShaderProgram & program, const std::array<float, 128> & anchor, const std::vector<int> & notes, float railLeft, float railRight){
	// Only the instances: the program of a depth map has no other uniform (setting a missing one would write
	// to location 0).
	std::vector<glm::mat4> mats;
	std::vector<glm::vec3> tints;
	std::vector<glm::vec3> glows;
	for(const Mesh & mesh : _meshes){
		instances(mesh, anchor, notes, railLeft, railRight, mats, tints, glows);
		if(mats.empty()){
			continue;
		}
		const size_t count = std::min(mats.size(), size_t(kMaxInstances));
		program.uniforms("instances", count, mats.data());
		glBindVertexArray(mesh.vao);
		glDrawArraysInstanced(GL_TRIANGLES, 0, mesh.count, GLsizei(count));
	}
	glBindVertexArray(0);
}

void Upright::drawMeshes(int frontFilter, bool shadowPass, const std::array<float, 128> & anchor, const std::vector<int> & notes, float railLeft, float railRight){
	std::vector<glm::mat4> mats;
	std::vector<glm::vec3> tints;
	std::vector<glm::vec3> glows;
	_program.uniform("shadowPass", shadowPass);
	// The keys glow from the inside; the light of the notes only touches the keys, it must not leak between them.
	_program.uniform("translucent", true);
	_program.uniform("noteLightsOn", frontFilter == 1);
	for(const Mesh & mesh : _meshes){
		if(frontFilter >= 0 && int(mesh.front) != frontFilter){
			continue;
		}
		instances(mesh, anchor, notes, railLeft, railRight, mats, tints, glows);
		if(mats.empty()){
			continue;
		}
		const size_t count = std::min(mats.size(), size_t(kMaxInstances));
		_program.uniforms("instances", count, mats.data());
		_program.uniforms("instanceColors", count, tints.data());
		_program.uniforms("instanceGlow", count, glows.data());
		const Material & mat = _materials[mesh.material];
		_program.uniform("albedo", mat.color);
		_program.uniform("specular", mat.specular);
		_program.uniform("gloss", mat.gloss);
		const bool textured = !shadowPass && mesh.uv && mat.texture >= 0;
		_program.uniform("textured", textured);
		if(textured){
			const Texture & tex = _textures[mat.texture];
			_program.texture("colorTex", tex.color, GL_TEXTURE_2D);
			_program.texture("normalTex", tex.normal, GL_TEXTURE_2D);
			_program.uniform("texMean", tex.mean);
			_program.uniform("texContrast", mat.contrast);
			_program.uniform("normalStrength", mat.normalStrength);
		}
		glBindVertexArray(mesh.vao);
		glDrawArraysInstanced(GL_TRIANGLES, 0, mesh.count, GLsizei(count));
	}
	glBindVertexArray(0);
}

glm::mat4 Upright::camera(const glm::vec2 & screen, float count, glm::vec3 * eyeOut) const {
	// Chosen by the owner with a free camera (22.11.2026, changed 24.11.2026): an ordinary perspective centred on the screen,
	// looking at a point above the levers.
	const float pitch = glm::radians(kActionPitch);
	const float yaw = glm::radians(kActionYaw);
	const glm::vec3 dir(std::sin(yaw) * std::cos(pitch), -std::sin(pitch), std::cos(yaw) * std::cos(pitch));
	const glm::vec3 target(kActionTarget.x * count, kActionTarget.y, kActionTarget.z);
	const glm::vec3 eye = target - dir * kActionDistance;
	if(eyeOut){
		*eyeOut = eye;
	}
	// The mod's world is left-handed (x right, y up, z towards the back): glm::lookAt would mirror the frame
	// and flip the winding of the faces. Same construction as the camera of the 3D keys instead.
	const glm::vec3 worldUp = std::abs(dir.y) > 0.999f ? glm::vec3(0.0f, 0.0f, 1.0f) : glm::vec3(0.0f, 1.0f, 0.0f);
	const glm::vec3 camRight = glm::normalize(glm::cross(worldUp, dir));
	const glm::vec3 camUp = glm::cross(dir, camRight);
	glm::mat4 view(1.0f);
	for(int c = 0; c < 3; ++c){
		view[c][0] = camRight[c];
		view[c][1] = camUp[c];
		view[c][2] = -dir[c];
	}
	view[3] = glm::vec4(-glm::dot(camRight, eye), -glm::dot(camUp, eye), glm::dot(dir, eye), 1.0f);
	const glm::mat4 proj = glm::perspective(glm::radians(kActionFov), screen.x / screen.y, 0.2f, 800.0f);
	return proj * view;
}

void Upright::draw(bool front, const glm::vec2 & invScreenSize, const Settings & settings){
	if(!_ready || !loaded()){
		return;
	}
	const glm::vec2 screen = 1.0f / invScreenSize;

	// Layout: the same columns as the notes and the 3D keys. Anchor of a note: the axis of its key lever.
	std::array<float, 128> anchor{};
	std::vector<int> notes;
	{
		int major = 0;
		for(int n = 0; n < 128; ++n){
			bool visible = false;
			if(!isMinorNote(n)){
				const int i = major - int(settings.minKeyMajor);
				visible = i >= 0 && i < int(settings.keyCount);
				anchor[n] = float(i) + _tailOffset[n % 12];
				++major;
			} else {
				// Same layout as the model (even steps of the levers): from the white key on the left.
				const int i = major - 1 - int(settings.minKeyMajor);
				visible = i >= 0 && i < int(settings.keyCount) - 1;
				anchor[n] = float(i) + _tailOffset[n % 12];
			}
			if(visible && n >= std::max(21, settings.minKey) && n <= std::min(108, settings.maxKey)){
				notes.push_back(n);
			}
		}
	}
	if(notes.empty()){
		return;
	}
	const float railLeft = anchor[notes.front()] - _railMargin;
	const float railRight = anchor[notes.back()] + _railMargin;

	// Fixed camera.
	const float count = float(settings.keyCount);
	_viewProj = camera(screen, count, &_eye);

	_program.use();
	_program.uniform("eye", _eye);
	_program.uniform("fillLight", settings.fillLight);
	_program.uniform("ambientLight", settings.ambientLight);
	// The bulb stands where it does on the 3D keys: on the line behind the visible part of the keys.
	const glm::vec3 bulb(settings.backLightPosition * count, settings.backLightHeight, _visibleEnd - 0.244f);
	_program.uniform("backLight", settings.backLight);
	_program.uniform("backLightPos", bulb);
	_program.uniform("backLightRadius", settings.backLightRadius);
	_program.uniform("backLightColor", settings.backLightColor);
	// LED strip: along the whole keyboard, above the back of the visible keys.
	_program.uniform("stripLight", settings.stripLight);
	_program.uniform("stripLightColor", settings.stripLightColor);
	_program.uniform("stripPos", glm::vec2(kStripHeight, _visibleEnd - kStripBack));	// also below, for its map
	_program.uniform("stripEnds", glm::vec2(railLeft, railRight));
	_program.uniform("noteLight", settings.noteLight);
	_program.uniform("noteLightRadius", settings.noteLightRadius);
	{
		// Where each played note touches its key: just above the key top, at the end of its visible part.
		constexpr int maxLights = 24;
		std::array<glm::vec3, maxLights> positions;
		std::array<glm::vec3, maxLights> colors;
		int lightCount = 0;
		const float blackTop = 0.514f;
		for(const auto & lit : settings.litNotes){
			_noteColors[lit.first] = lit.second;
		}
		for(const auto & lit : settings.litNotes){
			if(lightCount >= maxLights){
				break;
			}
			const int n = lit.first;
			if(std::find(notes.begin(), notes.end(), n) == notes.end()){
				continue;
			}
			positions[lightCount] = isMinorNote(n) ? glm::vec3(anchor[n], 0.142f + blackTop, _visibleEnd - 0.03f)
												   : glm::vec3(anchor[n], 0.142f, _visibleEnd - 0.244f);
			colors[lightCount] = lit.second;
			++lightCount;
		}
		_program.uniform("noteLightCount", lightCount);
		if(lightCount > 0){
			_program.uniforms("noteLights", size_t(lightCount), positions.data());
			_program.uniforms("noteLightColors", size_t(lightCount), colors.data());
		}
	}

	glDisable(GL_BLEND);
	glEnable(GL_DEPTH_TEST);
	glDepthFunc(GL_LESS);
	glDepthMask(GL_TRUE);

	// The LED strip map covers the strip and a little more on both sides.
	const glm::vec2 stripPos(kStripHeight, _visibleEnd - kStripBack);
	_stripMapX = glm::vec2(railLeft - 2.0f, railRight + 2.0f);
	_program.uniform("stripMapX", _stripMapX);
	_program.uniform("stripMapRange", kStripMapRange);

	if(!front){
		// Shadow maps of the bulb: a point light, so perspective maps from the bulb itself. One looks down (keys,
		// levers), one looks back (the action above the bulb, the strings, the harp).
		// upright.frag linearizes their depth with the same planes.
		// Fitted to the meshes each map shades (as upright.frag picks the map): boxes of the meshes at the notes on
		// screen, rails between their ends.
		std::vector<std::pair<glm::vec3, glm::vec3>> boxes;
		boxes.reserve(_meshes.size());
		for(const Mesh & mesh : _meshes){
			if(mesh.group == RAIL){
				boxes.emplace_back(glm::vec3(railLeft, mesh.boxMin.y, mesh.boxMin.z), glm::vec3(railRight, mesh.boxMax.y, mesh.boxMax.z));
				continue;
			}
			float lo = 1e9f, hi = -1e9f;
			for(int n : notes){
				if(((mesh.mask >> (n % 12)) & 1u) == 0 || n < mesh.minNote || n > mesh.maxNote){
					continue;
				}
				lo = std::min(lo, anchor[n]);
				hi = std::max(hi, anchor[n]);
			}
			if(lo <= hi){
				boxes.emplace_back(mesh.boxMin + glm::vec3(lo, 0.0f, 0.0f), mesh.boxMax + glm::vec3(hi, 0.0f, 0.0f));
			}
		}
		const auto usesBack = [&bulb](const glm::vec3 & p){ return p.z - bulb.z > bulb.y - p.y; };
		_lightViewProj = fittedLightViewProj(bulb, glm::vec3(0.0f, -1.0f, 0.0f), glm::vec3(0.0f, 0.0f, 1.0f), boxes, [&usesBack](const glm::vec3 & p){ return !usesBack(p); });
		_lightViewProjBack = fittedLightViewProj(bulb, glm::vec3(0.0f, 0.0f, 1.0f), glm::vec3(0.0f, 1.0f, 0.0f), boxes, usesBack);
		_program.uniform("lightNear", kLightNear);
		_program.uniform("lightFar", kLightFar);

		GLint previousFramebuffer = 0;
		GLint viewport[4];
		glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING, &previousFramebuffer);
		glGetIntegerv(GL_VIEWPORT, viewport);
		// Not sampled while they are render targets.
		_program.texture("shadowMap", 0, GL_TEXTURE_2D);
		_program.texture("shadowMapBack", 0, GL_TEXTURE_2D);
		_program.texture("stripShadowMap", 0, GL_TEXTURE_2D);
		const std::array<std::pair<GLuint, glm::mat4>, 2> bulbMaps = {{ {_shadowFramebuffer, _lightViewProj}, {_shadowBackFramebuffer, _lightViewProjBack} }};
		for(const auto & map : bulbMaps){
			glBindFramebuffer(GL_FRAMEBUFFER, map.first);
			glViewport(0, 0, _shadowSize, _shadowSize);
			glClear(GL_DEPTH_BUFFER_BIT);
			_program.uniform("shadowViewProj", map.second);
			drawMeshes(-1, true, anchor, notes, railLeft, railRight);
		}

		// LED strip: its own program, both faces (the map has no consistent winding).
		const GLboolean culling = glIsEnabled(GL_CULL_FACE);
		glDisable(GL_CULL_FACE);
		glBindFramebuffer(GL_FRAMEBUFFER, _stripFramebuffer);
		glViewport(0, 0, _stripSize.x, _stripSize.y);
		glClearDepth(1.0);
		glClear(GL_DEPTH_BUFFER_BIT);
		_stripProgram.use();
		_stripProgram.uniform("stripPos", stripPos);
		_stripProgram.uniform("stripMapX", _stripMapX);
		_stripProgram.uniform("stripMapRange", kStripMapRange);
		_stripProgram.uniform("stripMapSize", glm::vec2(_stripSize));
		drawDepth(_stripProgram, anchor, notes, railLeft, railRight);
		_program.use();
		if(culling){
			glEnable(GL_CULL_FACE);
		}
		glBindFramebuffer(GL_FRAMEBUFFER, GLuint(previousFramebuffer));
		glViewport(viewport[0], viewport[1], viewport[2], viewport[3]);

		// The action and, later, the keys share this depth buffer (nothing in between writes depth): seen from
		// behind or from the side, the action hides the keys and the case where it is in front of them.
		glClear(GL_DEPTH_BUFFER_BIT);
	}
	_program.uniform("viewProj", _viewProj);
	_program.uniform("lightViewProj", _lightViewProj);
	_program.uniform("lightViewProjBack", _lightViewProjBack);
	_program.uniform("depthRange", glm::vec2(0.0f, 1.0f));
	_program.texture("shadowMap", _shadowTexture, GL_TEXTURE_2D);
	_program.texture("shadowMapBack", _shadowBackTexture, GL_TEXTURE_2D);
	_program.texture("stripShadowMap", _stripTexture, GL_TEXTURE_2D);
	drawMeshes(front ? 1 : 0, false, anchor, notes, railLeft, railRight);

	glDisable(GL_DEPTH_TEST);
	glUseProgram(0);
	checkGLError();
}

void Upright::clean(){
	load("");
	_program.clean();
	_stripProgram.clean();
	deleteDepthTarget(_shadowTexture, _shadowFramebuffer);
	deleteDepthTarget(_shadowBackTexture, _shadowBackFramebuffer);
	deleteDepthTarget(_stripTexture, _stripFramebuffer);
	_ready = false;
}
