#version 330 core

layout(location = 0) in vec2 aPosition;
layout(location = 1) in vec2 aTexCoord;
layout(location = 2) in vec4 aTint;
layout(location = 3) in float aOpacity;
uniform vec2 u_resolution;
out vec2 v_uv;
out vec4 v_tint;
out float v_opacity;

void main() {
    v_uv = aTexCoord;
    v_tint = aTint;
    v_opacity = aOpacity;
    vec2 ndc = vec2(
        aPosition.x / max(u_resolution.x, 1.0) * 2.0 - 1.0,
        aPosition.y / max(u_resolution.y, 1.0) * 2.0 - 1.0
    );
    gl_Position = vec4(ndc, 0.0, 1.0);
}
