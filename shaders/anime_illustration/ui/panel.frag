#version 330 core

in vec2 v_uv;
in vec4 v_tint;
in float v_opacity;
uniform sampler2D u_texture;
uniform int u_use_texture;
out vec4 fragColor;

void main() {
    vec4 color = v_tint;
    if (u_use_texture != 0) {
        color *= texture(u_texture, v_uv);
    }
    color.a *= v_opacity;
    if (color.a < 0.003) {
        discard;
    }
    fragColor = color;
}
