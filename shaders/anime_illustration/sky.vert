#version 330 core

// Full-screen triangle for the anime sky. Far-plane depth lets the already
// drawn world reject every covered sky pixel, exactly like the night-sky pass.
layout(location = 0) in vec2 a_position;
layout(location = 1) in vec2 a_uv;
out vec2 v_uv;

void main() {
    v_uv = a_uv;
    gl_Position = vec4(a_position, 1.0, 1.0);
}