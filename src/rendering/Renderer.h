#pragma once
#include <gl3w/gl3w.h>
#include <glm/glm.hpp>

#include "../midi/MIDIFile.h"
#include "State.h"
#include "../helpers/ProgramUtilities.h"
#include "Upright.h"

#include <fstream>
#include <memory>
#include <vector>

class MIDIScene;

class Renderer {

public:

	void renderSetup();

	void upload(const std::shared_ptr<MIDIScene>& scene);

	void setScaleAndMinorWidth(const float scale, const float minorWidth);

	void setParticlesParameters(const float speed, const float expansion);

	void setKeyboardSizeAndFadeout(float keyboardHeight, float fadeOut);

	void setMinorEdgesAndHeight(bool minorEdges, float minorHeight);

	void setMinMaxKeys(int minKey, int minKeyMajor, int notesCount);

	void setOrientation(bool horizontal);

	/// Draw function
	void drawNotes(const std::shared_ptr<MIDIScene>& scene, float time, const glm::vec2 & invScreenSize, const State::NotesState & state, bool reverseScroll, bool prepass);
	
	void drawFlashes(const std::shared_ptr<MIDIScene>& scene, float time, const glm::vec2 & invScreenSize, const State::FlashesState& state);
	
	void drawParticles(const std::shared_ptr<MIDIScene>& scene, float time, const glm::vec2 & invScreenSize, const State::ParticlesState & state, bool prepass);
	
	void drawKeyboard(const std::shared_ptr<MIDIScene>& scene, float time, const glm::vec2 & invScreenSize, const glm::vec3 & edgeColor, const glm::vec3 & keyColor, const ColorArray & majorColors, const ColorArray & minorColors, bool highlightKeys);

	/// Upright piano mode: load its .piano model (empty path unloads), and why it failed if it did.
	bool loadUpright(const std::string & path);
	const std::string & uprightError() const { return _upright.error(); }
	bool uprightLoaded() const { return _upright.loaded(); }
	/// Notes laid out on the keys of the upright piano (its black keys are not where the flat ones are).
	void setUprightNotes(bool on){ _uprightNotes = on; }

	/// The action of the upright piano (front == false, right above the background image), or the visible
	/// part of its keys (front == true, in place of the keyboard). The notes fall in between.
	void drawUpright(const std::shared_ptr<MIDIScene>& scene, float time, const glm::vec2 & invScreenSize, const State::KeyboardState & state, const ColorArray & majorColors, const ColorArray & minorColors, bool front);

	void drawPedals(const std::shared_ptr<MIDIScene>& scene, float time, const glm::vec2 & invScreenSize, const State::PedalsState & state, float keyboardHeight, bool horizontalMode);

	void drawWaves(const std::shared_ptr<MIDIScene>& scene, float time, const glm::vec2 & invScreenSize, const State::WaveState & state, float keyboardHeight);

	void drawScore(const std::shared_ptr<MIDIScene>& scene, float time, const glm::vec2 & invScreenSize, const State::ScoreState & state, float measureScale, float qualityScale,  float keyboardHeight, bool horizontalMode, bool reverseScroll);

	void clean();

private:
	/// Key travel spring of the upright piano. Returns true when keys snap (paused, seeking).
	bool updateKeyTravel(const std::shared_ptr<MIDIScene>& scene, float time, const State::KeyboardState & state, float * step = nullptr);
	Upright _upright;
	std::string _uprightPath;
	bool _uprightNotes = false;
	
	ShaderProgram _programNotes;
	ShaderProgram _programFlashes;
	ShaderProgram _programParticules;
	ShaderProgram _programKeyMinors;
	ShaderProgram _programKeyMajors;
	/// Travel of each 3D key (0: rest, 1: bottom), animated by a spring so that presses have some weight.
	std::array<float, 128> _keyTravel{};
	std::array<float, 128> _keyVelocity{};
	std::array<float, 128> _keyPush{}; ///< Where the finger is: goes down in a time given by the velocity of the note.
	float _keyAnimTime = 0.0f;
	float _minorWidth = 1.0f;
	float _keyboardHeight = 0.25f;
	ShaderProgram _programPedals;
	ShaderProgram _programWave;
	ShaderProgram _programWaveNoise;
	ShaderProgram _programScoreBars;
	ShaderProgram _programScoreLabels;

	GLuint _notesDataBuffer;
	GLuint _keysDataBuffer;
	GLuint _quadVertices;
	GLuint _quadIndices;
	GLuint _waveVertices;
	GLuint _waveIndices;

	GLuint _vaoQuad;
	GLuint _vaoQuadWithNoteData;
	GLuint _vaoQuadWithKeyData;
	size_t _quadPrimitiveCount;

	GLuint _vaoWave;
	size_t _wavePrimitiveCount;

	GLuint _texParticles;
	GLuint _texFont;
	GLuint _texNoise;

	// Cached info.
	int _minKey{0};
	unsigned int _minKeyMajor{0};
	unsigned int _keyCount{128};
};
