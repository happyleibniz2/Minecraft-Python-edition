#version 330 core

// Anime open-world sky — a living canvas, not a backdrop.
//
//  * Painterly color script: distinct dawn / day / dusk / night palettes with a
//    subtle cel-banded gradient (the "Makoto Shinkai" look).
//  * Stylized celestials: an oversized warm sun with a soft halo, crepuscular
//    god rays, and a pale violet fantasy moon.
//  * Layered, weather-reactive clouds: sharp-edged cumulus with camera parallax
//    plus high cirrus wisps for depth; rain brings heavy dark overcast.
//  * Lore-rich night: a stylized Milky Way, twinkling two-tone stars and
//    flowing aurora curtains.
//
// One far-depth full-screen pass; the expensive night layers are gated so a
// daylight frame never pays for them.

in vec2 v_uv;
out vec4 fragColor;

uniform vec3 u_cameraForward;
uniform vec3 u_cameraRight;
uniform vec3 u_cameraUp;
uniform vec3 u_cameraPosition;
uniform float u_aspectRatio;
uniform float u_tanHalfFov;
uniform vec3 u_sunDirection;   // unit vector pointing at the sun
uniform float u_daylight;      // 0 (night) .. 1 (noon)
uniform float u_night;         // star/moon strength 0..1
uniform float u_gameTime;      // seconds, drives drift, twinkle and auroras
uniform float u_weather;       // 0 clear .. 1 overcast/rain
uniform vec2 u_wind;           // accumulated breeze offset (shared atmosphere)
uniform vec3 u_dayZenith;      // tunable daytime palette accents
uniform vec3 u_dayHorizon;
uniform vec3 u_twilightColor;
uniform vec3 u_sunColor;

// ---------------------------------------------------------------- noise ----
float hash21(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}

float hash11(float p) {
    return fract(sin(p * 127.1) * 43758.5453);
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
    for (int i = 0; i < 4; ++i) {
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

    float up = ray.y;                       // -1 below .. +1 zenith
    float t = clamp(up, 0.0, 1.0);
    float sunHeight = u_sunDirection.y;
    float daylight = clamp(u_daylight, 0.0, 1.0);
    float nightF = clamp(u_night, 0.0, 1.0);
    float twilight = clamp(1.0 - abs(sunHeight) / 0.45, 0.0, 1.0);
    twilight *= twilight;                   // tighter golden hours
    float dayMask = 1.0 - nightF;

    // ---------------------------------------------------- color script ----
    vec3 dayZenith    = vec3(0.16, 0.42, 0.92);
    vec3 dayMid       = vec3(0.40, 0.66, 0.97);
    vec3 dayHorizon   = vec3(0.74, 0.89, 1.00);
    vec3 nightZenith  = vec3(0.012, 0.022, 0.085);
    vec3 nightMid     = vec3(0.028, 0.045, 0.140);
    vec3 nightHorizon = vec3(0.055, 0.075, 0.190);
    vec3 duskZenith   = vec3(0.30, 0.22, 0.46);   // purple
    vec3 duskMid      = vec3(0.80, 0.42, 0.52);   // pink
    vec3 duskHorizon  = vec3(1.00, 0.60, 0.36);   // gold-orange

    vec3 zenith  = mix(nightZenith,  dayZenith,  daylight);
    vec3 mid     = mix(nightMid,     dayMid,     daylight);
    vec3 horizon = mix(nightHorizon, dayHorizon, daylight);
    zenith  = mix(zenith,  duskZenith,  twilight * 0.60);
    mid     = mix(mid,     duskMid,     twilight * 0.72);
    horizon = mix(horizon, duskHorizon, twilight * 0.85);
    // Let the tunable palette accents still influence the day sky.
    zenith  = mix(zenith,  u_dayZenith,  0.22 * daylight);
    horizon = mix(horizon, u_dayHorizon, 0.22 * daylight);

    vec3 sky = mix(horizon, mid, smoothstep(0.0, 0.22, t));
    sky = mix(sky, zenith, smoothstep(0.14, 0.72, t));

    // Subtle hand-inked cel bands.
    float seam = smoothstep(0.86, 1.0, fract(t * 8.0));
    sky *= 1.0 - seam * 0.040 * (0.30 + 0.70 * daylight);

    // Ground haze below the horizon blends into the world fog.
    sky = mix(sky, horizon * 0.72, clamp(-up * 4.0, 0.0, 1.0));

    // Warm azimuth glow toward the sun during the golden hours.
    vec3 sunFlat = normalize(vec3(u_sunDirection.x, 0.0, u_sunDirection.z)
                             + vec3(1e-4, 0.0, 1e-4));
    vec3 rayFlat = normalize(vec3(ray.x, 0.0, ray.z) + vec3(1e-4, 0.0, 1e-4));
    float azimuth = max(dot(sunFlat, rayFlat), 0.0);
    float horizonProx = 1.0 - clamp(t * 2.4, 0.0, 1.0);
    sky = mix(sky, u_twilightColor * 1.05,
              twilight * pow(azimuth, 3.0) * horizonProx * 0.55);

    // ------------------------------------------------- sun / moon / rays ----
    float sunDot = dot(ray, u_sunDirection);
    float sunDisk = smoothstep(0.99880, 0.99925, sunDot);      // oversized
    float sunHalo = pow(max(sunDot, 0.0), 120.0) * 0.55
                  + pow(max(sunDot, 0.0), 16.0) * 0.16;
    vec3 sunCol = mix(u_sunColor, vec3(1.0, 0.86, 0.58), twilight * 0.6);
    vec3 emissive = sunCol * (sunDisk * 1.5 + sunHalo) * dayMask;

    // Crepuscular (god) rays: radial streaks around the sun, strongest at
    // golden hour.  An orthonormal basis around the sun keeps this stable for
    // any sun elevation.
    vec3 gref = abs(u_sunDirection.y) < 0.95 ? vec3(0.0, 1.0, 0.0)
                                             : vec3(1.0, 0.0, 0.0);
    vec3 raySide = normalize(cross(u_sunDirection, gref));
    vec3 rayUpRef = cross(raySide, u_sunDirection);
    float ang = atan(dot(ray, raySide), dot(ray, rayUpRef));
    float streak = 0.5 + 0.5 * sin(ang * 16.0 + u_gameTime * 0.04
                   + 2.2 * sin(ang * 3.0 + u_gameTime * 0.02));
    streak = pow(streak, 4.0);
    float rayField = pow(max(sunDot, 0.0), 5.0) * streak;
    emissive += vec3(1.0, 0.92, 0.72) * rayField
              * (0.25 + 0.75 * twilight) * 0.30 * dayMask;

    // ---- Shattered fantasy moon ----------------------------------------
    // A pale violet disk veined with glowing cyan/violet fissures over mottled
    // maria, with limb darkening for roundness and a soft halo. It is an
    // unmistakable landmark — a "sky as compass" focal point for the world.
    //
    // NOTE: the engine's light_direction is pre-flipped to the upper hemisphere
    // (it always points at the dominant light source).  The moon is only drawn
    // at night (nightF gate), and at night that flipped direction *is* the
    // anti-sun vector — i.e. where the moon belongs — so the moon shares the
    // sun's uniform here.  Using -u_sunDirection would pin it below the
    // horizon and it would never be seen.
    vec3 moonDir = u_sunDirection;
    float moonDot = dot(ray, moonDir);
    vec3 moonSurface = vec3(0.0);
    if (moonDot > 0.997) {
        // Orthonormal basis around the moon axis (stable at any elevation).
        vec3 mref = abs(moonDir.y) < 0.95 ? vec3(0.0, 1.0, 0.0)
                                          : vec3(1.0, 0.0, 0.0);
        vec3 mSide = normalize(cross(moonDir, mref));
        vec3 mUp = cross(mSide, moonDir);
        // Tangent-plane offset from the moon centre, normalised to disk space.
        // The 0.06 divisor gives an oversized ~3.4-degree-radius fantasy moon.
        vec2 mnuv = vec2(dot(ray, mSide), dot(ray, mUp))
                  / max(moonDot, 1e-3) / 0.06;
        float mr = length(mnuv);
        float disk = smoothstep(1.0, 0.93, mr);
        if (disk > 0.001) {
            // Mottled "maria" and gentle limb darkening.
            float mottle = fbm(mnuv * 2.6 + 7.0);
            vec3 base = mix(vec3(0.90, 0.87, 0.98), vec3(0.68, 0.66, 0.86),
                            mottle * 0.75);
            base *= 1.0 - 0.22 * smoothstep(0.5, 1.0, mr);
            // Glowing shattered fissures: bright veins where a noise field
            // crosses zero, fading out towards the rim.
            float vein = fbm(mnuv * 3.2 - 3.0) - 0.5;
            float fissure = (1.0 - smoothstep(0.0, 0.085, abs(vein)))
                          * smoothstep(1.02, 0.50, mr);
            vec3 glow = mix(vec3(0.45, 0.78, 1.0), vec3(0.78, 0.55, 1.0),
                            fbm(mnuv * 1.4)) * fissure * 1.7;
            moonSurface = (base + glow) * disk;
        }
    }
    float moonHalo = pow(max(moonDot, 0.0), 260.0) * 0.30;
    emissive += (moonSurface * 1.25 + vec3(0.92, 0.82, 1.0) * moonHalo) * nightF;

    sky += emissive;

    // ------------------------------------------------------- night sky ----
    if (nightF > 0.02) {
        // Two-tone twinkling stars.
        vec2 starUv = ray.xz / (up + 0.6) * 30.0;
        vec2 cell = floor(starUv);
        float h = hash21(cell);
        if (h > 0.972) {
            vec2 f = fract(starUv) - 0.5;
            float d = length(f);
            float tw = 0.5 + 0.5 * sin(u_gameTime * 2.4 + h * 70.0);
            float bright = (h - 0.972) / 0.028;
            vec3 starCol = mix(vec3(0.80, 0.86, 1.0), vec3(1.0, 0.90, 0.78),
                               hash11(h * 91.0));
            sky += starCol * smoothstep(0.16, 0.0, d) * tw * bright
                 * nightF * clamp(up * 5.0, 0.0, 1.0);
        }
        // Stylized Milky Way band with nebular mottling.
        vec3 mwAxis = normalize(vec3(0.45, 0.72, 0.52));
        float mwBand = 1.0 - smoothstep(0.0, 0.22, abs(dot(ray, mwAxis)));
        float mwNoise = fbm(ray.xz * 6.0 + ray.y * 5.0 + 3.7);
        vec3 milkyWay = mix(vec3(0.34, 0.40, 0.62), vec3(0.56, 0.50, 0.68), mwNoise)
                      * mwBand * (0.35 + 0.65 * mwNoise) * nightF * 0.45;
        sky += milkyWay;
        // Flowing aurora curtains across the upper night sky.
        float auroraMask = smoothstep(0.05, 0.35, up)
                         * (1.0 - smoothstep(0.55, 0.95, up));
        if (auroraMask > 0.001) {
            float aAng = atan(ray.z, ray.x);
            float c1 = fbm(vec2(aAng * 1.6 + u_gameTime * 0.020,
                                up * 2.5 - u_gameTime * 0.035));
            float c2 = fbm(vec2(aAng * 3.0 - u_gameTime * 0.015, up * 4.0 + 9.0));
            float band = smoothstep(0.45, 0.75, c1 * 0.7 + c2 * 0.3);
            vec3 auroraCol = mix(vec3(0.10, 0.85, 0.45),
                                 vec3(0.45, 0.25, 0.85), c2);
            sky += auroraCol * band * auroraMask * nightF * 0.35;
        }
    }

    // ---------------------------------------------------------- clouds ----
    if (up > 0.008) {
        vec2 parallax = u_cameraPosition.xz * 0.0016;

        // High cirrus wisps (far layer, subtle). They ride the same shared
        // breeze as the cumulus below, but slower — as higher cloud does.
        vec2 cirrusUv = (ray.xz / (up + 0.20)) * 0.12 + parallax * 0.5
                      + u_wind * 0.4;
        float wisps = fbm(vec2(cirrusUv.x * 1.2 + cirrusUv.y * 3.0,
                               cirrusUv.y * 0.6));
        wisps = smoothstep(0.55, 0.85, wisps)
              * (1.0 - smoothstep(0.30, 0.95, up) * 0.35);
        vec3 cirrusCol = mix(vec3(0.90, 0.93, 1.0), duskHorizon, twilight * 0.40);
        cirrusCol = mix(cirrusCol, cirrusCol * vec3(0.30, 0.35, 0.50), nightF);
        float cirrusAlpha = wisps * smoothstep(0.02, 0.25, up) * 0.35
                          * (1.0 - u_weather * 0.5);
        sky = mix(sky, cirrusCol, cirrusAlpha);

        // Low sharp-edged cumulus (near layer, with parallax + lighting).
        vec2 cumulusUv = (ray.xz / (up + 0.085)) * 0.30 + parallax + u_wind;
        float base = fbm(cumulusUv * 1.5);
        float detail = fbm(cumulusUv * 3.4 + 11.0);
        float density = base * 0.72 + detail * 0.28;
        float coverage = mix(0.52, 0.34, u_weather);
        float puff = smoothstep(coverage, coverage + 0.07, density);  // crisp edge
        float topLight = smoothstep(coverage, coverage + 0.26, density);
        vec3 cumulusCol = mix(vec3(0.60, 0.66, 0.82), vec3(1.0, 0.985, 0.96),
                              topLight);
        // Golden-hour rim toward the sun.
        cumulusCol = mix(cumulusCol, duskHorizon,
                         twilight * horizonProx * 0.35 * azimuth);
        // Rain rolls in as heavy dark overcast.
        cumulusCol = mix(cumulusCol, vec3(0.30, 0.33, 0.40), u_weather * 0.65);
        // Night clouds cool and darken.
        cumulusCol = mix(cumulusCol, cumulusCol * vec3(0.28, 0.33, 0.50), nightF);
        float cumulusAlpha = puff * smoothstep(0.008, 0.10, up)
                           * mix(0.94, 1.0, u_weather);
        sky = mix(sky, cumulusCol, cumulusAlpha);
    }

    // ------------------------------------------- anime vibrance grade ----
    float luminance = dot(sky, vec3(0.2126, 0.7152, 0.0722));
    sky = mix(vec3(luminance), sky, 1.16);
    sky = clamp(sky, 0.0, 1.0);
    sky = pow(sky, vec3(0.98));

    fragColor = vec4(sky, 1.0);
}