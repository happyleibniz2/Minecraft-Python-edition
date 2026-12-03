#version 330 core

layout(location = 0) in vec2 aPosition;
layout(location = 1) in vec2 aTexCoord;
uniform vec2 u_resolution;
out vec2 v_uv;

void main() {
    v_uv = aTexCoord;
    vec2 ndc = vec2(
        aPosition.x / max(u_resolution.x, 1.0) * 2.0 - 1.0,
        aPosition.y / max(u_resolution.y, 1.0) * 2.0 - 1.0
    );
    gl_Position = vec4(ndc, 0.0, 1.0);
}
