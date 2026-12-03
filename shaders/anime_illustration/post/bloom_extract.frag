#version 330 core

in vec2 v_uv;
uniform sampler2D u_scene;
uniform float u_bloom_threshold;
out vec4 fragColor;

void main() {
    vec3 color = texture(u_scene, v_uv).rgb;
    float brightness = max(color.r, max(color.g, color.b));
    // A small soft knee gives bright painted highlights a gradual ramp. It is
    // deterministic color math only: no noise or additional screen effects.
    const float knee = 0.25;
    float soft = clamp(brightness - u_bloom_threshold + knee, 0.0, 1.0);
    soft = soft * soft / (4.0 * knee + 0.0001);
    float contribution = max(brightness - u_bloom_threshold, 0.0) + soft;
    fragColor = vec4(color * (contribution / max(brightness, 0.0001)), 1.0);
}
