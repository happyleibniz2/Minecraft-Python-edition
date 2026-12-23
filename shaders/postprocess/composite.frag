#version 330 core

// Final composite: bloom + screen-space god rays + depth of field + ambient
// occlusion + time-of-day color grading + vignette + underwater absorption.
// Every effect is scaled by a 0..1 strength uniform, so a quality step of OFF
// (0.0) costs a single texture fetch and no branching work.
in vec2 v_uv;

uniform sampler2D u_scene;    // lit color
uniform sampler2D u_bloom;    // blurred bright pass
uniform sampler2D u_depth;    // linear-device depth in .r (0..1 window space)

uniform float u_bloom_intensity;
uniform float u_exposure;
uniform float u_contrast;
uniform float u_saturation;
uniform vec3  u_grade_tint;   // time-of-day multiply tint
uniform float u_vignette;
uniform float u_underwater;   // 0..1
uniform vec3  u_underwater_color;
uniform float u_underwater_strength;

uniform float u_godray_strength;
uniform vec2  u_sun_uv;       // sun position in UV space (may be off-screen)
uniform float u_sun_visible;  // 0..1

uniform float u_dof_strength;
uniform float u_dof_focus;    // linear distance that stays sharp
uniform float u_dof_range;

uniform float u_ao_strength;
uniform float u_ao_radius;

uniform vec2  u_resolution;
uniform float u_near;
uniform float u_far;

out vec4 fragColor;

const int GODRAY_SAMPLES = 12;
const int DOF_SAMPLES = 8;
const int AO_SAMPLES = 8;

// Window-space depth [0,1] -> linear eye distance.
float linearize(float d) {
    float z = d * 2.0 - 1.0;
    return (2.0 * u_near * u_far) / (u_far + u_near - z * (u_far - u_near));
}

float luminance(vec3 c) {
    return dot(c, vec3(0.2126, 0.7152, 0.0722));
}

void main() {
    vec3 scene = texture(u_scene, v_uv).rgb;
    float depth = linearize(texture(u_depth, v_uv).r);
    vec2 texel = 1.0 / u_resolution;

    // --- Screen-space god rays: radial march toward the sun, occluded by ---
    // geometry (a nearer sample darkens the shaft).
    vec3 godray = vec3(0.0);
    if (u_godray_strength > 0.0 && u_sun_visible > 0.0) {
        vec2 direction = (u_sun_uv - v_uv) * (1.0 / float(GODRAY_SAMPLES));
        vec2 cursor = v_uv;
        float illumination = 1.0;
        float decay = 0.94;
        for (int i = 0; i < GODRAY_SAMPLES; ++i) {
            cursor += direction;
            vec3 s = texture(u_scene, clamp(cursor, vec2(0.0), vec2(1.0))).rgb;
            float d = linearize(texture(u_depth, clamp(cursor, vec2(0.0), vec2(1.0))).r);
            // Only bright, far (sky-like) samples contribute light shafts.
            float bright = smoothstep(0.55, 1.0, luminance(s));
            float occluded = step(d, depth - 0.5);
            godray += s * bright * illumination * (1.0 - occluded * 0.85);
            illumination *= decay;
        }
        godray /= float(GODRAY_SAMPLES);
        godray *= u_godray_strength * u_sun_visible;
    }

    // --- Depth of field: blend toward a small kernel blur by circle of confusion.
    vec3 dofColor = scene;
    if (u_dof_strength > 0.0) {
        float coc = clamp(abs(depth - u_dof_focus) / max(u_dof_range, 0.001), 0.0, 1.0);
        coc *= u_dof_strength;
        if (coc > 0.01) {
            float angle = float(gl_FragCoord.y) * 0.35;
            vec3 accum = scene;
            float radius = coc * 6.0;
            for (int i = 0; i < DOF_SAMPLES; ++i) {
                float a = angle + float(i) * (6.2831853 / float(DOF_SAMPLES));
                vec2 offset = vec2(cos(a), sin(a)) * texel * radius;
                accum += texture(u_scene, clamp(v_uv + offset, vec2(0.0), vec2(1.0))).rgb;
            }
            dofColor = mix(scene, accum / float(DOF_SAMPLES + 1), coc);
        }
    }

    // --- Ambient occlusion: horizon-free depth-difference ring approximation.
    float ao = 1.0;
    if (u_ao_strength > 0.0) {
        float occlusion = 0.0;
        float center = depth;
        for (int i = 0; i < AO_SAMPLES; ++i) {
            float a = float(i) * (6.2831853 / float(AO_SAMPLES)) + v_uv.x * 3.0;
            vec2 offset = vec2(cos(a), sin(a)) * texel * u_ao_radius;
            float nd = linearize(texture(u_depth, clamp(v_uv + offset, vec2(0.0), vec2(1.0))).r);
            float diff = center - nd;
            // Neighbours nearer than the centre occlude it; far neighbours do not.
            occlusion += clamp(diff * 2.0, 0.0, 1.0) * step(diff, 6.0);
        }
        ao = 1.0 - (occlusion / float(AO_SAMPLES)) * u_ao_strength;
        ao = clamp(ao, 0.25, 1.0);
    }

    vec3 color = dofColor * ao;
    color += texture(u_bloom, v_uv).rgb * u_bloom_intensity;
    color += godray;

    // --- Underwater absorption: distance fog toward the water colour.
    if (u_underwater > 0.0) {
        float murk = clamp(depth / 24.0, 0.0, 1.0) * u_underwater_strength;
        color = mix(color, u_underwater_color, murk * u_underwater);
    }

    // --- Color grading ---
    color *= max(u_exposure, 0.0);
    color = (color - 0.5) * u_contrast + 0.5;
    float lum = luminance(color);
    color = mix(vec3(lum), color, u_saturation);
    color *= u_grade_tint;

    // --- Vignette ---
    if (u_vignette > 0.0) {
        vec2 d = v_uv - vec2(0.5);
        float r = length(d) * 1.41421356;
        float vig = smoothstep(1.05, 0.35, r);
        color *= mix(1.0, vig, u_vignette);
    }

    fragColor = vec4(max(color, vec3(0.0)), 1.0);
}