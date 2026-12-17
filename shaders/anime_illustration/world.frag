#version 330 core

in vec3 v_worldpos;
in vec4 v_color;
in vec2 v_uv;
in float v_torch;
in float v_sky;
in float v_view_distance;

uniform sampler2D texture0;
uniform vec3 u_camera_position;
uniform float u_ambient_strength;
uniform float u_rim_strength;
uniform float u_spec_exp;
uniform float u_spec_intensity;
uniform vec3 u_sky_color;
uniform vec3 u_sun_color;
uniform vec3 u_sun_direction;
uniform float u_wrap_gamma;
uniform float u_torch_strength;
uniform int movingLightCount;
uniform vec4 movingLights[8];
uniform float u_alpha_cutoff;
uniform float u_alpha_scale;
uniform vec3 u_fog_color;
uniform float u_fog_start;
uniform float u_fog_end;

// The existing mesh has no material-ID vertex attribute. The additive
// renderer supplies this value per existing texture batch instead.
// 0 STONE, 1 ORGANIC, 2 METAL, 3 CRYSTAL, 4 WOOD, 5 WATER.
uniform int u_material_id;

out vec4 fragColor;

void main() {
    vec4 texel = texture(texture0, v_uv);
    float alpha = texel.a * v_color.a * u_alpha_scale;
    if (alpha < u_alpha_cutoff) {
        discard;
    }

    // Reconstruct the flat voxel-face normal from world-space derivatives.
    // This adds no vertex attribute and remains deterministic per surface.
    vec3 N = normalize(cross(dFdx(v_worldpos), dFdy(v_worldpos)));
    vec3 V = normalize(u_camera_position - v_worldpos);
    if (dot(N, V) < 0.0) {
        N = -N;
    }
    vec3 L = normalize(u_sun_direction);
    vec3 H = normalize(L + V);

    vec3 baseTint = vec3(0.94, 0.98, 1.08); // STONE: cool painted base
    vec3 rimColor = vec3(0.36, 0.62, 1.00);
    float rimScale = 0.72;
    float specScale = 0.32;
    float specExpScale = 0.72;
    float emissiveEdge = 0.0;
    float subsurface = 0.0;
    float anisotropic = 0.0;

    if (u_material_id == 1) { // ORGANIC: warm, soft, faint transmission tint
        baseTint = vec3(1.08, 1.025, 0.93);
        rimColor = vec3(1.00, 0.58, 0.34);
        rimScale = 1.15;
        specScale = 0.22;
        specExpScale = 0.42;
        subsurface = 0.12;
    } else if (u_material_id == 2) { // METAL: tight highlight + directional streak
        baseTint = vec3(0.96, 1.01, 1.10);
        rimColor = vec3(0.48, 0.78, 1.00);
        rimScale = 0.88;
        specScale = 1.65;
        specExpScale = 2.40;
        anisotropic = 0.12;
    } else if (u_material_id == 3) { // CRYSTAL: emissive chromatic edge
        baseTint = vec3(0.94, 1.04, 1.18);
        rimColor = vec3(0.30, 0.88, 1.00);
        rimScale = 1.70;
        specScale = 1.30;
        specExpScale = 1.80;
        emissiveEdge = 0.85;
    } else if (u_material_id == 4) { // WOOD: warm broad highlight, subtle grain-free streak
        baseTint = vec3(1.07, 0.99, 0.88);
        rimColor = vec3(0.95, 0.52, 0.30);
        rimScale = 0.82;
        specScale = 0.48;
        specExpScale = 0.80;
        anisotropic = 0.035;
    } else if (u_material_id == 5) { // WATER: cool soft rim and restrained highlight
        baseTint = vec3(0.86, 0.98, 1.14);
        rimColor = vec3(0.26, 0.76, 0.96);
        rimScale = 1.00;
        specScale = 0.90;
        specExpScale = 1.60;
    }

    float NdotL = dot(N, L);
    float wrap = 0.5 + 0.5 * NdotL;
    wrap = pow(clamp(wrap, 0.0, 1.0), 1.0 / max(u_wrap_gamma, 0.001));

    float rim = pow(1.0 - max(dot(N, V), 0.0), 3.0)
                * u_rim_strength * rimScale;
    float spec = pow(max(dot(N, H), 0.0), max(1.0, u_spec_exp * specExpScale))
                 * u_spec_intensity * specScale;

    vec3 tangent = abs(N.y) > 0.99 ? vec3(1.0, 0.0, 0.0)
                                   : normalize(cross(vec3(0.0, 1.0, 0.0), N));
    float streak = pow(max(1.0 - abs(dot(tangent, H)), 0.0), 24.0)
                   * anisotropic * u_spec_intensity;

    vec3 base = texel.rgb * v_color.rgb * baseTint;
    float skyVisibility = clamp(v_sky, 0.0, 1.0);
    float ambientVisibility = mix(0.08, 1.0, skyVisibility);
    vec3 ambient = u_sky_color * u_ambient_strength * ambientVisibility;
    vec3 illumination = ambient + u_sun_color * (0.28 + 0.72 * wrap) * skyVisibility;
    float localLight=v_torch;
    for (int i=0; i<movingLightCount; ++i)
        localLight=max(localLight,movingLights[i].w/15.0-distance(v_worldpos,movingLights[i].xyz)/7.75);
    illumination += vec3(1.15, 0.65, 0.32) * localLight * u_torch_strength;

    vec3 color = base * illumination;
    // Direct-sun rim/specular highlights cannot leak through a cave roof.
    color += rimColor * rim * (u_sky_color * 0.55 + 0.45) * skyVisibility;
    color += u_sun_color * (spec + streak) * skyVisibility;
    color += base * vec3(0.12, 0.045, 0.018) * subsurface * (1.0 - wrap) * skyVisibility;
    color += rimColor * rim * emissiveEdge;

    float fogRange = max(0.001, u_fog_end - u_fog_start);
    float fogAmount = smoothstep(0.0, 1.0,
        clamp((v_view_distance - u_fog_start) / fogRange, 0.0, 1.0));
    color = mix(color, u_fog_color, fogAmount);
    fragColor = vec4(color, alpha);
}
