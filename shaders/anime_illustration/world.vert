#version 330 core

// Additive anime world path. Locations mirror the existing world VBO data;
// no meshing format or original shader is changed.
layout(location = 0) in vec3 aPosition;
layout(location = 1) in vec4 aColor;
layout(location = 2) in vec4 aTexLight;

uniform mat4 u_projection;
uniform mat4 u_view;

out vec3 v_worldpos;
out vec4 v_color;
out vec2 v_uv;
out float v_torch;
out float v_sky;
out float v_view_distance;

void main() {
    v_worldpos = aPosition;
    v_color = aColor;
    v_uv = aTexLight.xy;
    v_torch = aTexLight.z;
    v_sky = aTexLight.w;
    vec4 viewPosition = u_view * vec4(aPosition, 1.0);
    v_view_distance = length(viewPosition.xyz);
    gl_Position = u_projection * viewPosition;
}
