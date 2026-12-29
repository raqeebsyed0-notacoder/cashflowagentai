import{g as s,M as o}from"./chunk-runtime-chunk-ZUHRLVOX.js";import{t as r}from"./chunk-runtime-chunk-MOUH5ZQS.js";import{Q as f,j as a}from"./chunk-runtime-chunk-FKSX7UED.js";import{t as c,f as m}from"./chunk-runtime-chunk-FET6WSRM.js";import{M as n,e as i,$ as v}from"./chunk-runtime-updater-7YDUOTW5.js";import"./app.js";var p=class extends f{constructor(){super("SplineLutEffect",`
uniform highp sampler3D lutTexture;
uniform vec3 lutScale;
uniform vec3 lutOffset;
uniform vec2 lutTexel;
uniform float lutIntensity;

void mainImage(const in vec4 inputColor, const in vec2 uv, out vec4 outputColor) {
	vec3 lutCoord = clamp(inputColor.rgb * lutScale + lutOffset, 0.0, 1.0) * lutTexel.x + lutTexel.y;
	vec3 lutGraded = texture(lutTexture, lutCoord).rgb;
	outputColor = vec4(mix(inputColor.rgb, lutGraded, lutIntensity), inputColor.a);
}
`,{blendFunction:a.NORMAL,uniforms:new Map([["lutTexture",new n(null)],["lutScale",new n(new i(1,1,1))],["lutOffset",new n(new i(0,0,0))],["lutTexel",new n(new v(1,0))],["lutIntensity",new n(0)]])})}},y=class extends r{constructor(){super(p),this._look="",this._intensity=1,this._active=!1}get look(){return this._look}set look(t){if(t===this._look)return;this._look=t;let e=this.effect.uniforms,u=typeof t=="string"?s(t):null;if(u){let l=o(u.lut);this._active=!0,e.get("lutTexture").value=u.texture,e.get("lutScale").value.fromArray(l.scale),e.get("lutOffset").value.fromArray(l.offset),e.get("lutTexel").value.set(l.texelScale,l.texelOffset)}else this._active=!1,e.get("lutTexture").value=null,m(`lut look "${String(t)}"`,"webgl");this._syncIntensity()}get intensity(){return this._intensity}set intensity(t){this._intensity=typeof t=="number"&&Number.isFinite(t)?Math.min(1,Math.max(0,t)):1,this._syncIntensity()}_syncIntensity(){this.effect.uniforms.get("lutIntensity").value=this._active?this._intensity:0}};c("lut",()=>new y);
