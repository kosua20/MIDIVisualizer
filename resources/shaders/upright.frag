#version 330

in INTERFACE {
	vec3 pos;
	vec3 nor;
	vec4 lightPos;
	flat int instance;
	vec2 uv;
	vec4 tangent;
} In;

#define MAX_INSTANCES 128
uniform vec3 instanceColors[MAX_INSTANCES]; ///< Per-instance tint (strings: steel or copper), (1,1,1) otherwise.
uniform vec3 instanceGlow[MAX_INSTANCES]; ///< Light inside each key (color of its note, times how far it is pressed).
uniform bool translucent = false; ///< Keys made of a milky material, lit from the inside when played.
uniform bool noteLightsOn = true; ///< Lights of the notes (only on the keys: they must not leak between them).
uniform vec3 albedo;
uniform float specular;
uniform float gloss;
uniform vec3 eye;
uniform sampler2D shadowMap;
uniform mat4 lightViewProj; ///< Shadow map of the bulb, looking down.
uniform sampler2D shadowMapBack;
uniform mat4 lightViewProjBack; ///< Its second map, looking back.
uniform sampler2D stripShadowMap; ///< Shadow map of the LED strip (upright_strip.vert).
uniform vec2 stripMapX;
uniform float stripMapRange = 40.0;
uniform float lightNear = 0.5; ///< Planes of its perspective.
uniform float lightFar = 120.0;
uniform bool shadowPass = false;

// Same lights as the 3D keys (keys3d.frag), on the same settings.
uniform float fillLight = 0.7;
uniform float ambientLight = 0.7;
uniform float backLight = 60.0; ///< Warm bulb.
uniform vec3 backLightPos; ///< Its position, computed on the CPU from its settings.
uniform float backLightRadius = 1.3;
uniform vec3 backLightColor = vec3(1.0, 0.72, 0.38);
uniform float stripLight = 1.0; ///< LED strip along the keyboard.
uniform vec3 stripLightColor = vec3(1.0, 0.93, 0.82);
uniform vec2 stripPos; ///< Its (y, z).
uniform vec2 stripEnds; ///< Its x extent.
#define MAX_NOTE_LIGHTS 24
uniform vec3 noteLights[MAX_NOTE_LIGHTS]; ///< Where each played note touches its key.
uniform vec3 noteLightColors[MAX_NOTE_LIGHTS];
uniform int noteLightCount = 0;
uniform float noteLight = 10.0;
uniform float noteLightRadius = 2.0;
// Textured materials (.piano v4): brightness detail around the material color, and relief from a normal map.
uniform bool textured = false;
uniform sampler2D colorTex;
uniform sampler2D normalTex;
uniform float texMean = 0.5;
uniform float texContrast = 0.0;
uniform float normalStrength = 0.0;

out vec4 fragColor;

/// Shadow of the bulb in one of its maps: a perspective map seen from the bulb. Depths are compared along its axis,
/// in world units (the map depth is linearized). inside: false when the point is outside that map (then lit).
/// n: normal facing the bulb, the lookup is made just off the surface.
float shadowIn(sampler2D map, mat4 viewProj, vec3 n, out bool inside){
	inside = false;
	vec2 texel = 1.0 / vec2(textureSize(map, 0));
	// The map holds the faces turned away from the bulb (its view flips the winding, culling keeps those):
	// lit surfaces never shadow themselves, a small offset is enough and the shadows stay attached.
	const float bias = 0.01;
	vec4 lp = viewProj * vec4(In.pos + n * 0.02, 1.0);
	if(lp.w <= lightNear){
		return 1.0;
	}
	vec3 p = lp.xyz / lp.w * 0.5 + 0.5;
	if(any(lessThan(p.xy, vec2(0.0))) || any(greaterThan(p.xy, vec2(1.0)))){
		return 1.0;
	}
	inside = true;
	// 3x3 texels, each test weighted by how much of it a 3-texel box centred on the point covers: the shadow edge
	// is a smooth ramp instead of texel steps.
	vec2 size = vec2(textureSize(map, 0));
	vec2 st = p.xy * size - 0.5;
	vec2 f = fract(st);
	vec2 base = (floor(st) + 0.5) / size;
	float lit = 0.0;
	for(int i = -1; i <= 2; ++i){
		float wx = i == -1 ? 1.0 - f.x : (i == 2 ? f.x : 1.0);
		for(int j = -1; j <= 2; ++j){
			float wy = j == -1 ? 1.0 - f.y : (j == 2 ? f.y : 1.0);
			float d = texture(map, base + vec2(i, j) * texel).r * 2.0 - 1.0;
			float occluder = 2.0 * lightNear * lightFar / (lightFar + lightNear - d * (lightFar - lightNear));
			lit += ((lp.w - bias > occluder) ? 0.0 : 1.0) * wx * wy;
		}
	}
	return lit / 9.0;
}

/// Shadow of the bulb: two maps, one looking down (keys, levers), one looking back (action, strings, harp).
float shadow(vec3 n){
	vec3 d = In.pos - backLightPos;
	bool inside;
	if(d.z > -d.y){
		float s = shadowIn(shadowMapBack, lightViewProjBack, n, inside);
		if(inside){
			return s;
		}
	}
	float s = shadowIn(shadowMap, lightViewProj, n, inside);
	if(inside){
		return s;
	}
	return shadowIn(shadowMapBack, lightViewProjBack, n, inside);
}

/// Shadow of the LED strip (upright_strip.vert): looked up at the angle of the point around the strip.
float stripShadow(vec3 n){
	vec3 q = In.pos + n * 0.03;
	vec2 rel = vec2(q.z - stripPos.y, q.y - stripPos.x);
	float r = length(rel);
	vec2 size = vec2(textureSize(stripShadowMap, 0));
	vec2 uv = vec2((clamp(q.x, stripEnds.x, stripEnds.y) - stripMapX.x) / (stripMapX.y - stripMapX.x),
				   atan(rel.y, rel.x) / 6.28318531 + 0.5);
	// A neighbouring texel sees the same surface a bit further or closer: allow for it.
	float bias = 0.02 + r * 2.0 * 6.28318531 / size.y;
	float lit = 0.0;
	for(int i = -1; i <= 1; ++i){
		for(int j = -1; j <= 1; ++j){
			float occluder = texture(stripShadowMap, uv + vec2(i, j) / size).r * stripMapRange;
			lit += (r - bias > occluder) ? 0.0 : 1.0;
		}
	}
	return lit / 9.0;
}

vec3 shade(vec3 n, vec3 v, vec3 l, vec3 base, float g, float sp, vec3 color, float amount){
	float ndl = max(dot(n, l), 0.0);
	float s = pow(max(dot(n, normalize(l + v)), 0.0), g) * sp;
	return (base * ndl + s) * color * amount;
}

void main(){
	if(shadowPass){
		fragColor = vec4(1.0);
		return;
	}
	vec3 n = normalize(In.nor);
	vec3 v = normalize(eye - In.pos);
	vec3 base = albedo * instanceColors[In.instance];
	if(textured){
		float lum = texture(colorTex, In.uv).r;
		base *= max(1.0 + (lum / max(texMean, 1e-3) - 1.0) * texContrast, 0.0);
		vec3 nm = texture(normalTex, In.uv).rgb * 2.0 - 1.0;
		nm.xy *= normalStrength;
		vec3 t = normalize(In.tangent.xyz - n * dot(n, In.tangent.xyz));
		vec3 b = cross(n, t) * In.tangent.w;
		n = normalize(t * nm.x + b * nm.y + n * nm.z);
	}
	if(dot(normalize(In.nor), v) < 0.0){
		n = -n;
	}
	vec3 p = In.pos;

	// Ambient light takes the color of the bulb: the whole scene is bathed in its warmth.
	vec3 color = base * 0.085 * backLightColor * ambientLight;
	vec3 fillDir = normalize(vec3(0.0, 0.25, -1.0));
	color += shade(n, v, fillDir, base, gloss, specular * 0.2, vec3(0.30, 0.31, 0.34), fillLight);

	// The bulb, with the shadows of the action.
	if(backLight > 0.0){
		vec3 l = backLightPos - p;
		float dl = length(l);
		l /= dl;
		float fall = backLight / (1.0 + pow(dl / max(backLightRadius, 0.01), 2.0));
		vec3 nl = dot(normalize(In.nor), l) < 0.0 ? -normalize(In.nor) : normalize(In.nor);
		color += shade(n, v, l, base, gloss, specular, backLightColor, fall * shadow(nl));
	}

	// LED strip: a line light along x, facing down (lambertian emitter: the most straight down, nothing upwards).
	// Lit from the nearest point of the line, falling off as 1/r like a long source (softer than the bulb's 1/r^2),
	// fading out past its ends, with its shadow map.
	if(stripLight > 0.0){
		vec3 toStrip = vec3(clamp(p.x, stripEnds.x, stripEnds.y), stripPos.x, stripPos.y) - p;
		float ds = length(toStrip);
		vec3 ls = toStrip / max(ds, 1e-4);
		float fall = stripLight * 0.6 / (1.0 + ds) * clamp(ls.y, 0.0, 1.0);
		vec3 ns = dot(normalize(In.nor), ls) < 0.0 ? -normalize(In.nor) : normalize(In.nor);
		color += shade(n, v, ls, base, gloss, specular * 0.6, stripLightColor, fall * stripShadow(ns));
	}

	// Light from the point where each played note touches its key.
	float reach = 4.0 * noteLightRadius;
	for(int i = 0; i < (noteLightsOn ? noteLightCount : 0); ++i){
		vec3 lp = noteLights[i];
		if(abs(lp.x - p.x) > reach){
			continue;
		}
		for(int s = 0; s < 2; ++s){
			vec3 l = lp + vec3(0.0, float(s) * 3.0 * 0.142, 0.0) - p;
			float dl = length(l);
			l /= dl;
			float fall = noteLight * (s == 0 ? 0.7 : 0.3) / (1.0 + pow(dl / noteLightRadius, 2.0));
			fall *= clamp((reach - dl) / (2.0 * noteLightRadius), 0.0, 1.0);
			color += shade(n, v, l, base, gloss, specular * 1.3, noteLightColors[i], fall);
		}
	}

	// Lit from the inside: the light comes out more where the material is seen at a grazing angle
	// (edges, thin parts), like milky plastic.
	if(translucent){
		float edge = pow(1.0 - abs(dot(n, v)), 1.5);
		color += instanceGlow[In.instance] * (0.55 + 1.2 * edge);
	}

	// Soft tone mapping, so that light does not clip. Applied to the brightest channel and the color scaled with it:
	// the hue stays (per channel, a warm light burned the lit parts white and left the rest of a key yellow).
	float peak = max(max(color.r, color.g), color.b);
	if(peak > 1e-5){
		float mapped = min((1.0 - exp(-peak * 1.15)) / (1.0 - exp(-1.15)), 1.0);
		color *= mapped / peak;
	}
	fragColor = vec4(color, 1.0);
}
