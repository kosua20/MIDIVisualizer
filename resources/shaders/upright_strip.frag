#version 330

// See upright_strip.vert. The angle is not linear over a triangle: where the rasterized place of a fragment is too
// far from its real angle (a triangle crossing the seam in front of the strip, or seen under a wide angle), it is
// left out. The depth written is the real distance.
in vec3 pos;

uniform vec2 stripPos;
uniform float stripMapRange;
uniform vec2 stripMapSize; ///< In texels.

void main(){
	vec2 rel = vec2(pos.z - stripPos.y, pos.y - stripPos.x);
	float angle = atan(rel.y, rel.x);
	float raster = (gl_FragCoord.y / stripMapSize.y) * 6.28318531 - 3.14159265;
	float d = abs(angle - raster);
	d = min(d, 6.28318531 - d);
	if(d > 3.0 * 6.28318531 / stripMapSize.y){
		discard;
	}
	gl_FragDepth = clamp(length(rel) / stripMapRange, 0.0, 1.0);
}
