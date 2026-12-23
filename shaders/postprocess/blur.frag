#version 330 core

// Separable 9-tap Gaussian blur. ``u_direction`` is either (1/w, 0) or
// (0, 1/h); used for the bloom downsample chain and the depth-of-field blur.
in vec2 v_uv;
uniform sampler2D u_image;
uniform vec2 u_direction;   // signed texel step, e.g. (1/width, 0)
uniform float u_radius;     // spread multiplier
out vec4 fragColor;

const float WEIGHTS[5] = float[](0.227027, 0.194594, 0.121621, 0.054054, 0.016216);

void main() {
    vec3 result = texture(u_image, v_uv).rgb * WEIGHTS[0];
    for (int i = 1; i < 5; ++i) {
        vec2 offset = u_direction * float(i) * u_radius;
        result += texture(u_image, v_uv + offset).rgb * WEIGHTS[i];
        result += texture(u_image, v_uv - offset).rgb * WEIGHTS[i];
    }
    fragColor = vec4(result, 1.0);
}