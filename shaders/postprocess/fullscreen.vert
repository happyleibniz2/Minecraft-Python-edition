#version 330 core

// Full-screen triangle shared by every post-process pass. Attribute locations
// match rendering.visual_styles.gl_utils.create_fullscreen_triangle():
// location 0 = clip-space position, location 1 = 0..2 UV.
layout(location = 0) in vec2 aPosition;
layout(location = 1) in vec2 aTexCoord;
out vec2 v_uv;

void main() {
    v_uv = aTexCoord;
    gl_Position = vec4(aPosition, 0.0, 1.0);
}