#version 330 core

in vec2 v_uv;
uniform sampler2D u_scene;
uniform sampler2D u_bloom;
uniform float u_bloom_intensity;
uniform float u_exposure;
uniform float u_contrast;
uniform float u_saturation;
uniform float u_temperature;
uniform float u_tint;
out vec4 fragColor;

void main() {
    vec4 scene = texture(u_scene, v_uv);
    vec3 bloom = texture(u_bloom, v_uv).rgb;
    vec3 color = scene.rgb + bloom * u_bloom_intensity;

    color *= max(u_exposure, 0.0);
    color = (color - 0.5) * u_contrast + 0.5;
    float luminance = dot(color, vec3(0.2126, 0.7152, 0.0722));
    color = mix(vec3(luminance), color, u_saturation);
    color *= vec3(1.0 + 0.12 * u_temperature,
                  1.0 + 0.035 * u_temperature,
                  1.0 - 0.12 * u_temperature);
    color *= vec3(1.0 - 0.05 * u_tint,
                  1.0 + 0.10 * u_tint,
                  1.0 - 0.05 * u_tint);
    fragColor = vec4(max(color, vec3(0.0)), scene.a);
}
