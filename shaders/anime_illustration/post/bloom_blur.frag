#version 330 core

in vec2 v_uv;
uniform sampler2D u_image;
uniform vec2 u_direction;
uniform float u_bloom_radius;
out vec4 fragColor;

void main() {
    vec2 step_uv = u_direction * u_bloom_radius;
    vec3 color = texture(u_image, v_uv).rgb * 0.2270270270;
    color += texture(u_image, v_uv + step_uv * 1.3846153846).rgb * 0.3162162162;
    color += texture(u_image, v_uv - step_uv * 1.3846153846).rgb * 0.3162162162;
    color += texture(u_image, v_uv + step_uv * 3.2307692308).rgb * 0.0702702703;
    color += texture(u_image, v_uv - step_uv * 3.2307692308).rgb * 0.0702702703;
    fragColor = vec4(color, 1.0);
}
