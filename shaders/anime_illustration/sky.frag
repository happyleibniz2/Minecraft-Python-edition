#version 330 core

// Stylized anime sky: a vivid cel-banded gradient, a warm glowing sun (or a
// pale moon and twinkling stars at night) and soft puffy cumulus clouds that
// drift overhead. Drawn as one far-depth full-screen pass that replaces both
// the realistic atmosphere dome and the volumetric clouds in anime mode.

in vec2 v_uv;
out vec4 fragColor;

uniform vec3 u_cameraForward;
uniform vec3 u_cameraRight;
uniform vec3 u_cameraUp;
uniform float u_aspectRatio;
uniform float u_tanHalfFov;
uniform vec3 u_sunDirection;   // unit vector pointing at the sun
uniform float u_daylight;      // 0 (night) .. 1 (noon)
uniform float u_night;         // star/moon strength 0..1
uniform float u_gameTime;      // seconds, drives cloud drift and twinkle
uniform float u_weather;       // 0 clear .. 1 overcast
uniform vec3 u_dayZenith;      // daytime palette (top of sky)
uniform vec3 u_dayHorizon;     // daytime palette (horizon)
uniform vec3 u_twilightColor;  // sunrise/sunset warmth
uniform vec3 u_sunColor;

float hash21(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}

float vnoise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    float a = hash21(i);
    float b = hash21(i + vec2(1.0, 0.0));
    float c = hash21(i + vec2(0.0, 1.0));
    float d = hash21(i + vec2(1.0, 1.0));
    return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}

float fbm(vec2 p) {
    float value = 0.0;
    float amplitude = 0.5;
    for (int i = 0; i < 5; ++i) {
        value += amplitude * vnoise(p);
        p *= 2.03;
        amplitude *= 0.5;
    }
    return value;
}

void main() {
    vec2 ndc = v_uv * 2.0 - 1.0;
    vec3 ray = normalize(u_cameraForward
        + u_cameraRight * ndc.x * u_aspectRatio * u_tanHalfFov
        + u_cameraUp * ndc.y * u_tanHalfFov);

    float up = clamp(ray.y, -1.0, 1.0);
    float t = clamp(up, 0.0, 1.0);

    // ---- cel-banded sky gradient, darkened and shifted at night ----------
    vec3 nightZenith = vec3(0.015, 0.03, 0.10);
    vec3 nightHorizon = vec3(0.04, 0.07, 0.18);
    vec3 zenith = mix(nightZenith, u_dayZenith, u_daylight);
    vec3 horizon = mix(nightHorizon, u_dayHorizon, u_daylight);
    vec3 sky = mix(horizon, zenith, pow(t, 0.62));

    // Subtle darker seam at the top of each band: a hand-inked cel look.
    float bands = 7.0;
    float bandT = t * bands;
    float bandFrac = fract(bandT);
    float seam = smoothstep(0.80, 1.0, bandFrac);
    sky *= 1.0 - seam * 0.05 * u_daylight;

    // Ground haze below the horizon line.
    sky = mix(sky, horizon * 0.8, clamp(-up * 3.0, 0.0, 1.0));

    // ---- twilight warmth around the sun's azimuth ------------------------
    float sunHeight = u_sunDirection.y;
    float twilight = clamp(1.0 - abs(sunHeight) / 0.42, 0.0, 1.0);
    vec3 sunFlat = normalize(vec3(u_sunDirection.x, 0.0, u_sunDirection.z) + vec3(1e-4, 0.0, 1e-4));
    vec3 rayFlat = normalize(vec3(ray.x, 0.0, ray.z) + vec3(1e-4, 0.0, 1e-4));
    float azimuth = max(dot(sunFlat, rayFlat), 0.0);
    float horizonProximity = 1.0 - clamp(t * 2.1, 0.0, 1.0);
    sky = mix(sky, u_twilightColor, twilight * pow(azimuth, 2.0) * horizonProximity * 0.85);

    // ---- sun, moon and stars ---------------------------------------------
    float sunDot = dot(ray, u_sunDirection);
    float sunDisk = smoothstep(0.99930, 0.99958, sunDot);
    float sunGlow = pow(max(sunDot, 0.0), 340.0) * 0.55
                  + pow(max(sunDot, 0.0), 22.0) * 0.12;
    vec3 moonDir = -u_sunDirection;
    float moonDot = dot(ray, moonDir);
    float moonDisk = smoothstep(0.99952, 0.99974, moonDot);
    float moonGlow = pow(max(moonDot, 0.0), 480.0) * 0.22;
    float dayMask = 1.0 - u_night;
    vec3 celestial = u_sunColor * (sunDisk * 1.25 + sunGlow) * dayMask
                   + vec3(0.92, 0.95, 1.0) * (moonDisk * 1.1 + moonGlow) * u_night;

    vec3 stars = vec3(0.0);
    if (u_night > 0.02 && up > -0.02) {
        vec2 starUv = ray.xz / (up + 0.55) * 26.0;
        vec2 cell = floor(starUv);
        float h = hash21(cell);
        if (h > 0.977) {
            vec2 f = fract(starUv) - 0.5;
            float d = length(f);
            float twinkle = 0.55 + 0.45 * sin(u_gameTime * 2.6 + h * 60.0);
            float brightness = (h - 0.977) / 0.023;
            stars = vec3(0.9, 0.94, 1.0)
                  * smoothstep(0.17, 0.0, d) * twinkle * brightness;
        }
    }
    stars *= u_night * clamp(up * 4.0, 0.0, 1.0);

    // ---- soft puffy anime cumulus ----------------------------------------
    vec3 cloudColor = vec3(0.0);
    float cloudAlpha = 0.0;
    if (up > 0.015) {
        vec2 cloudUv = ray.xz / (up + 0.12) * 0.32;
        cloudUv += vec2(u_gameTime * 0.0045, u_gameTime * 0.0022);
        float base = fbm(cloudUv * 1.4);
        float detail = fbm(cloudUv * 3.1 + 11.0);
        float density = base * 0.72 + detail * 0.28;
        float coverage = mix(0.54, 0.36, u_weather);
        float puff = smoothstep(coverage, coverage + 0.15, density);
        float topLight = smoothstep(coverage, coverage + 0.30, density);
        vec3 lit = vec3(1.0, 0.99, 0.96);
        vec3 shadow = vec3(0.70, 0.77, 0.90);
        cloudColor = mix(shadow, lit, topLight);
        cloudColor = mix(cloudColor, cloudColor * vec3(0.34, 0.40, 0.56), u_night);
        cloudColor = mix(cloudColor, u_twilightColor, twilight * horizonProximity * 0.30);
        float horizonFade = smoothstep(0.015, 0.16, up);
        cloudAlpha = puff * horizonFade * mix(0.90, 1.0, u_weather);
    }

    // ---- composite + anime vibrance --------------------------------------
    vec3 color = sky + stars + celestial;
    color = mix(color, cloudColor, cloudAlpha);
    float luminance = dot(color, vec3(0.2126, 0.7152, 0.0722));
    color = mix(vec3(luminance), color, 1.16);
    color = clamp(color, 0.0, 1.0);
    color = pow(color, vec3(0.98));

    fragColor = vec4(color, 1.0);
}