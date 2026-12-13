#version 330 core

layout(location = 0) in vec2 a_position;
layout(location = 1) in vec2 a_uv;
out vec2 v_uv;

void main() {
    v_uv = a_uv;
    // Far-plane depth lets the world pass reject every covered sky pixel.
    gl_Position = vec4(a_position, 1.0, 1.0);
}
