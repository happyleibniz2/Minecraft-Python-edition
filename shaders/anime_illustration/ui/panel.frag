#version 330 core

in vec2 v_uv;
uniform sampler2D u_texture;
uniform int u_use_texture;
uniform vec4 u_tint;
uniform float u_opacity;
out vec4 fragColor;

void main() {
    vec4 color = u_tint;
    if (u_use_texture != 0) {
        color *= texture(u_texture, v_uv);
    }
    color.a *= u_opacity;
    if (color.a < 0.003) {
        discard;
    }
    fragColor = color;
}
