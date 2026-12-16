#version 120
uniform sampler2D gtexture;
uniform float skyLight;
uniform float rainStrength;
varying vec4 uvLight;
varying vec4 tint;
void main() {
    vec4 texel = texture2D(gtexture, uvLight.xy) * tint;
    float light = clamp(0.16 + max(uvLight.z, uvLight.w * skyLight), 0.0, 1.0);
    vec3 amber = mix(vec3(1.13, 1.02, 0.82), vec3(0.92, 0.95, 1.02), rainStrength);
    gl_FragColor = vec4(texel.rgb * light * amber, texel.a);
}
