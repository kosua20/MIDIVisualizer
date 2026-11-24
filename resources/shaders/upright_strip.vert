#version 330

// Shadow map of the LED strip of the upright piano. The strip is a line along x: a point is lit by the nearest point
// of the line, along a ray across the keyboard (in y, z). The map is laid out by x (across) and by the angle of that
// ray around the line (up); it holds the distance to the line of the nearest surface. Faces are not culled.
layout(location = 0) in vec3 v;

#define MAX_INSTANCES 128
uniform mat4 instances[MAX_INSTANCES];
uniform vec2 stripPos; ///< (y, z) of the strip.
uniform vec2 stripMapX; ///< x covered by the map.
uniform float stripMapRange; ///< Largest distance stored.

out vec3 pos;

void main(){
	vec4 world = instances[gl_InstanceID] * vec4(v, 1.0);
	pos = world.xyz;
	vec2 rel = vec2(world.z - stripPos.y, world.y - stripPos.x);
	float angle = atan(rel.y, rel.x);
	gl_Position = vec4((world.x - stripMapX.x) / (stripMapX.y - stripMapX.x) * 2.0 - 1.0, angle / 3.14159265,
					   length(rel) / stripMapRange * 2.0 - 1.0, 1.0);
}
