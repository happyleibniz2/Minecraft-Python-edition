#version 330 core

in vec2 v_uv;
out vec4 fragColor;

uniform vec3 u_cameraForward;
uniform vec3 u_cameraRight;
uniform vec3 u_cameraUp;
uniform vec3 u_horizonColor;
uniform vec3 u_zenithColor;
uniform float u_aspectRatio;
uniform float u_tanHalfFov;
uniform float u_night;
uniform float u_gameTime;
uniform float u_blackHoleEnabled;
uniform int u_starLayers;
uniform int u_galaxyOctaves;
uniform int u_diskSteps;
uniform int u_lensSteps;

const float PI = 3.141592653589793;
const float TAU = 6.283185307179586;
const vec3 BH_DIRECTION = vec3(-0.38959, 0.34874, -0.85280);
const vec3 BH_RIGHT = vec3(0.90964, 0.0, -0.41545);
const vec3 BH_UP = vec3(0.14485, 0.93690, 0.31718);
const vec3 GALAXY_NORMAL = vec3(0.21210, 0.89634, -0.39022);

float hash12(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}

vec3 hash33(vec3 p) {
    p = fract(p * vec3(0.1031, 0.1030, 0.0973));
    p += dot(p, p.yxz + 33.33);
    return fract((p.xxy + p.yxx) * p.zyx);
}

float valueNoise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    f = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash12(i), hash12(i + vec2(1.0, 0.0)), f.x),
               mix(hash12(i + vec2(0.0, 1.0)), hash12(i + vec2(1.0)), f.x), f.y);
}

float galaxyFbm(vec2 p) {
    float sum = 0.0;
    float amplitude = 0.55;
    float norm = 0.0;
    mat2 turn = mat2(0.80, -0.60, 0.60, 0.80);
    for (int octave = 0; octave < 7; ++octave) {
        if (octave >= u_galaxyOctaves) break;
        sum += valueNoise(p) * amplitude;
        norm += amplitude;
        p = turn * p * 2.07 + vec2(7.3, 11.9);
        amplitude *= 0.52;
    }
    return sum / max(norm, 0.001);
}

vec3 starLayer(vec3 direction, float scale, float seed) {
    vec3 p = direction * scale;
    vec3 cell = floor(p);
    vec3 local = fract(p);
    vec3 random = hash33(cell + vec3(seed * 7.13, seed * 3.71, seed * 11.17));
    vec3 starPosition = 0.12 + random * 0.76;
    float distanceToStar = length(local - starPosition);
    float exists = step(0.72, random.x);
    float magnitude = mix(0.20, 2.1, pow(random.y, 3.0));
    float core = (1.0 - smoothstep(0.012, 0.085, distanceToStar)) * exists;
    float halo = (1.0 - smoothstep(0.02, 0.24, distanceToStar)) * 0.16 * exists;
    float twinkle = 0.82 + 0.18 * sin(u_gameTime * (0.7 + random.z * 1.8)
                                      + random.x * 91.0 + seed);
    vec3 warm = vec3(1.0, 0.74, 0.48);
    vec3 white = vec3(0.92, 0.96, 1.0);
    vec3 blue = vec3(0.48, 0.70, 1.0);
    vec3 tint = random.z < 0.22 ? warm : (random.z > 0.80 ? blue : white);
    float sparkle = pow(max(0.0, 1.0 - distanceToStar * 4.0), 5.0)
                    * step(0.975, random.y) * exists;
    return tint * (core * magnitude * twinkle + halo * magnitude + sparkle * 0.35);
}

vec3 starField(vec3 direction) {
    vec3 stars = vec3(0.0);
    for (int layer = 0; layer < 7; ++layer) {
        if (layer >= u_starLayers) break;
        float index = float(layer);
        stars += starLayer(direction, 105.0 + index * 79.0, 1.0 + index * 13.0)
                 * (1.0 / (1.0 + index * 0.16));
    }
    return stars;
}

vec3 milkyWay(vec3 direction) {
    float latitude = abs(dot(direction, GALAXY_NORMAL));
    float broadBand = exp(-latitude * 7.5);
    float brightBand = exp(-latitude * 24.0);
    vec2 coordinates = vec2(atan(direction.z, direction.x) * 2.2,
                            direction.y * 5.0 + direction.x * 1.7);
    float cloud = galaxyFbm(coordinates * 2.0 + vec2(3.0, 8.0));
    float detail = galaxyFbm(coordinates * 5.3 - vec2(17.0, 2.0));
    float dust = smoothstep(0.38, 0.72,
        galaxyFbm(coordinates * 3.1 + vec2(23.0, 5.0)));
    float lane = 1.0 - dust * brightBand * 0.88;
    vec3 violet = vec3(0.105, 0.070, 0.235);
    vec3 blue = vec3(0.085, 0.205, 0.390);
    vec3 pearl = vec3(0.52, 0.49, 0.62);
    vec3 nebula = mix(violet, blue, cloud);
    nebula = mix(nebula, pearl, pow(cloud, 3.0) * 0.70);
    float intensity = broadBand * (0.12 + cloud * 0.72)
                      + brightBand * detail * 0.34;
    return nebula * intensity * lane * 1.55;
}

vec2 blackHolePlane(vec3 ray) {
    return vec2(dot(ray, BH_RIGHT), dot(ray, BH_UP)) / 0.155;
}

vec3 lensedDirection(vec3 ray, vec2 plane) {
    if (u_blackHoleEnabled < 0.5 || dot(ray, BH_DIRECTION) <= 0.0) return ray;
    float radiusSquared = dot(plane, plane);
    if (radiusSquared > 18.0) return ray;
    float bend = 0.0034 / (radiusSquared + 0.11);
    vec2 offset = plane * bend;
    return normalize(ray - BH_RIGHT * offset.x - BH_UP * offset.y);
}

vec3 accretionDisk(vec2 plane, vec3 background) {
    float radius = length(plane);
    if (radius > 3.1) return background;

    vec2 diskPlane = vec2(plane.x, plane.y / 0.31);
    float diskRadius = length(diskPlane);
    float angle = atan(diskPlane.y, diskPlane.x);
    float disk = 0.0;
    for (int stepIndex = 0; stepIndex < 72; ++stepIndex) {
        if (stepIndex >= u_diskSteps) break;
        float samplePosition = (float(stepIndex) + 0.5) / float(u_diskSteps);
        float sampleRadius = mix(0.58, 1.95, samplePosition);
        float radial = exp(-abs(diskRadius - sampleRadius) * 19.0);
        float spiral = angle * 7.0 - sampleRadius * 16.0
                       - u_gameTime * (1.2 + 1.8 / sampleRadius);
        float turbulence = valueNoise(vec2(sampleRadius * 31.0, angle * 2.0)) * 4.0;
        float filaments = 0.68 + 0.32 * sin(spiral + turbulence);
        disk += radial * filaments;
    }
    disk /= max(float(u_diskSteps), 1.0);
    disk *= smoothstep(0.52, 0.66, diskRadius)
            * (1.0 - smoothstep(1.65, 2.05, diskRadius)) * 7.5;

    float heat = 1.0 - smoothstep(0.58, 1.95, diskRadius);
    vec3 outerFire = vec3(1.00, 0.105, 0.012);
    vec3 amber = vec3(1.00, 0.43, 0.055);
    vec3 innerLight = vec3(0.82, 0.91, 1.00);
    vec3 diskColor = mix(outerFire, amber, smoothstep(0.0, 0.55, heat));
    diskColor = mix(diskColor, innerLight, pow(heat, 3.0));
    float doppler = 0.42 + 1.65 * smoothstep(-1.0, 1.0,
                                             -diskPlane.x / max(diskRadius, 0.01));
    vec3 color = background + diskColor * disk * doppler * 2.8;

    float photonRing = exp(-abs(radius - 0.485) * 82.0);
    float ringDetail = 0.0;
    for (int sampleIndex = 0; sampleIndex < 32; ++sampleIndex) {
        if (sampleIndex >= u_lensSteps) break;
        float a = float(sampleIndex) / float(max(u_lensSteps, 1)) * TAU;
        vec2 point = vec2(cos(a), sin(a)) * 0.485;
        ringDetail += exp(-length(plane - point) * 75.0)
                      * (0.70 + 0.30 * sin(a * 5.0 - u_gameTime));
    }
    ringDetail = ringDetail * 5.0 / max(float(u_lensSteps), 1.0);
    color += vec3(0.48, 0.67, 1.0) * photonRing * 0.55;
    color += vec3(1.0, 0.56, 0.17) * ringDetail * 1.6;
    color += vec3(0.20, 0.25, 0.65) * exp(-max(radius - 0.45, 0.0) * 2.8) * 0.055;

    // The event horizon stays truly black, while the near side of the disk
    // crosses it and the lensed far side forms the iconic upper/lower arcs.
    float horizon = smoothstep(0.405, 0.455, radius);
    color = mix(vec3(0.00002, 0.00003, 0.00008), color, horizon);
    float frontDisk = exp(-abs(plane.y) * 82.0)
                      * (1.0 - smoothstep(1.10, 1.85, abs(plane.x)))
                      * smoothstep(0.06, 0.24, abs(plane.x));
    color += mix(amber, innerLight, 0.35) * frontDisk * 0.72;
    return color;
}

void main() {
    vec2 ndc = v_uv * 2.0 - 1.0;
    vec3 ray = normalize(u_cameraForward
        + u_cameraRight * (ndc.x * u_aspectRatio * u_tanHalfFov)
        + u_cameraUp * (ndc.y * u_tanHalfFov));
    float altitude = smoothstep(-0.12, 0.82, ray.y);
    vec3 sky = mix(u_horizonColor, u_zenithColor, altitude);

    vec3 color = sky;
    if (u_night > 0.001) {
        vec2 plane = blackHolePlane(ray);
        vec3 backgroundRay = lensedDirection(ray, plane);
        vec3 celestial = milkyWay(backgroundRay) + starField(backgroundRay);
        color += celestial * u_night;

        if (u_blackHoleEnabled > 0.5 && dot(ray, BH_DIRECTION) > 0.0
                && length(plane) < 3.1) {
            color = mix(sky + starField(ray) * u_night * 0.35,
                        accretionDisk(plane, color), u_night);
        }
    }

    // Gentle highlight rolloff keeps the hot disk detailed instead of clipping
    // the entire accretion ring to flat white on LDR framebuffers.
    vec3 highlights = max(color - vec3(1.0), vec3(0.0));
    color = min(color, vec3(1.0)) + highlights / (1.0 + highlights);
    fragColor = vec4(color, 1.0);
}
