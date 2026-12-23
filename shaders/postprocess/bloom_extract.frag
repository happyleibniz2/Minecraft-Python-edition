#version 330 core

// Bright-pass: keep only pixels above the bloom threshold, with a soft knee so
// highlights ramp in gradually instead of popping.
in vec2 v_uv;
uniform sampler2D u_scene;
uniform float u_threshold;
out vec4 fragColor;

void main() {
    vec3 color = texture(u_scene, v_uv).rgb;
    float brightness = max(color.r, max(color.g, color.b));
    const float knee = 0.3;
    float soft = clamp(brightness - u_threshold + knee, 0.0, 2.0 * knee);
    soft = soft * soft / (4.0 * knee + 0.0001);
    float contribution = max(brightness - u_threshold, 0.0) + soft;
    fragColor = vec4(color * (contribution / max(brightness, 0.0001)), 1.0);
}