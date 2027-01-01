import{o as E,t as N,l as C}from"./chunk-runtime-chunk-GFTBNL2W.js";import{g as A}from"./chunk-runtime-chunk-LOR2RDBR.js";import{bD as $,f3 as Y,bE as K,a1 as Z,eD as J,o as ee,dY as G,bt as te,f4 as M,f5 as L,f6 as ie,cq as se,e as m,bw as Q,g as z,f7 as ne,cc as re,ak as D,a$ as ae,a as I,bk as P,eM as X,f8 as oe,s as le,i as ue,F as ce,cS as B,eq as he,f9 as de,fa as me,fb as pe,$ as O}from"./chunk-runtime-updater-7YDUOTW5.js";import"./app.js";var c=new pe,_=new m,q=new O,W=new O,k=new O,fe=class{constructor(e){this.geometry=e.geometry,this.randomFunction=Math.random,this.indexAttribute=this.geometry.index,this.positionAttribute=this.geometry.getAttribute("position"),this.normalAttribute=this.geometry.getAttribute("normal"),this.colorAttribute=this.geometry.getAttribute("color"),this.uvAttribute=this.geometry.getAttribute("uv"),this.weightAttribute=null,this.distribution=null}setWeightAttribute(e){return this.weightAttribute=e?this.geometry.getAttribute(e):null,this}build(){let e=this.indexAttribute,t=this.positionAttribute,i=this.weightAttribute,s=e?e.count/3:t.count/3,n=new Float32Array(s);for(let o=0;o<s;o++){let u=1,h=3*o,l=3*o+1,d=3*o+2;e&&(h=e.getX(h),l=e.getX(l),d=e.getX(d)),i&&(u=i.getX(h)+i.getX(l)+i.getX(d)),c.a.fromBufferAttribute(t,h),c.b.fromBufferAttribute(t,l),c.c.fromBufferAttribute(t,d),u*=c.getArea(),n[o]=u}let r=new Float32Array(s),a=0;for(let o=0;o<s;o++)a+=n[o],r[o]=a;return this.distribution=r,this}setRandomGenerator(e){return this.randomFunction=e,this}sample(e,t,i,s){let n=this._sampleFaceIndex();return this._sampleFace(n,e,t,i,s)}_sampleFaceIndex(){let e=this.distribution[this.distribution.length-1];return this._binarySearch(this.randomFunction()*e)}_binarySearch(e){let t=this.distribution,i=0,s=t.length-1,n=-1;for(;i<=s;){let r=Math.ceil((i+s)/2);if(r===0||t[r-1]<=e&&t[r]>e){n=r;break}e<t[r]?s=r-1:i=r+1}return n}_sampleFace(e,t,i,s,n){let r=this.randomFunction(),a=this.randomFunction();r+a>1&&(r=1-r,a=1-a);let o=this.indexAttribute,u=3*e,h=3*e+1,l=3*e+2;return o&&(u=o.getX(u),h=o.getX(h),l=o.getX(l)),c.a.fromBufferAttribute(this.positionAttribute,u),c.b.fromBufferAttribute(this.positionAttribute,h),c.c.fromBufferAttribute(this.positionAttribute,l),t.set(0,0,0).addScaledVector(c.a,r).addScaledVector(c.b,a).addScaledVector(c.c,1-(r+a)),i!==void 0&&(this.normalAttribute!==void 0?(c.a.fromBufferAttribute(this.normalAttribute,u),c.b.fromBufferAttribute(this.normalAttribute,h),c.c.fromBufferAttribute(this.normalAttribute,l),i.set(0,0,0).addScaledVector(c.a,r).addScaledVector(c.b,a).addScaledVector(c.c,1-(r+a)).normalize()):c.getNormal(i)),s!==void 0&&this.colorAttribute!==void 0&&(c.a.fromBufferAttribute(this.colorAttribute,u),c.b.fromBufferAttribute(this.colorAttribute,h),c.c.fromBufferAttribute(this.colorAttribute,l),_.set(0,0,0).addScaledVector(c.a,r).addScaledVector(c.b,a).addScaledVector(c.c,1-(r+a)),s.r=_.x,s.g=_.y,s.b=_.z),n!==void 0&&this.uvAttribute!==void 0&&(q.fromBufferAttribute(this.uvAttribute,u),W.fromBufferAttribute(this.uvAttribute,h),k.fromBufferAttribute(this.uvAttribute,l),n.set(0,0).addScaledVector(q,r).addScaledVector(W,a).addScaledVector(k,1-(r+a))),this}};function w(e,t){let i=new le(e,t,t,ue,ce);return i.needsUpdate=!0,i}var ve=class{constructor(e){this.size=e,this.rows=[],this.previousStart=0,this.previousEnd=0,this.previousTime=-1/0,this.lastSpawn=new Float64Array(Math.ceil(e/4)).fill(-1/0),this.mask=new Uint8Array(e)}update(e,t,i,s,n){let r=Math.floor(t/(4*this.size)),a=i?Math.min(this.lastSpawn.length,Math.ceil((t+i)/(4*this.size))):r;this.lastSpawn.fill(s,this.previousStart,this.previousEnd),this.lastSpawn.fill(s,r,a),this.previousStart=r,this.previousEnd=a;let o=Math.fround(Math.min(s,this.previousTime))-Math.fround(n);this.previousTime=s,this.rows.length=0;for(let l=0;l<this.size;l++){let d=Math.max(this.lastSpawn[l>>>2],this.lastSpawn[this.size-1-l>>>2]);d!==-1/0&&Math.fround(d)>=o&&this.rows.push(l)}if(4*this.rows.length>=3*this.size){this.rows.length=this.size;for(let l=0;l<this.size;l++)this.rows[l]=l}let u=0,h=!1;for(let l=0;l<this.size;l++){let d=this.rows[u]===l?1:0;u+=d,this.mask[l]!==d&&(h=!0,this.mask[l]=d)}if(h){u=0;for(let l=0;l<this.size;l++)for(let d of this.rows)e[u++]=l/(this.size-1),e[u++]=d/(this.size-1);return u/2}}},F=class{constructor(e,t,i,s){this.type="SphereEmitterShape",this.targetMesh=void 0,this.size=e,this.type=i,this.textureSize=function(a){let o=Math.ceil(Math.sqrt(a));return Math.max(o,1)}(t),this.targetMesh=(s==null?void 0:s.geometry.type)==="BufferGeometry"||(s==null?void 0:s.type)==="Mesh"&&s&&s.geometry.hasAttribute("position")&&s.geometry.hasAttribute("normal")?s:this.getMesh(i,1);let{positionsTexture:n,directionsTexture:r}=function(a,o){let{positions:u,normals:h}=function(l,d,v=3){let y=new Float32Array(d*v),b=new Float32Array(d*v),S=new m,g=new m,T=new fe(l).build();for(let p=0;p<y.length;p+=v)T.sample(S,g),S.toArray(y,p),g.toArray(b,p);return{positions:y,normals:b}}(a,o*o,4);return{positionsTexture:w(u,o),directionsTexture:w(h,o)}}(this.targetMesh,this.textureSize);this.positionsTexture=n,this.directionsTexture=r}getMesh(e,t){let i=null;switch(e){case"SphereEmitterShape":i=new B(.5*t,32,32);break;case"TorusEmitterShape":i=new me(.5*t,.3,15,40);break;case"ConeEmitterShape":i=new de(t,t,15);break;case"BoxEmitterShape":i=new he(t,t,t);break;case"PlaneEmitterShape":i=new X(t,t),i.rotateX(-Math.PI/2);break;default:i=new B(t,32,32)}return new I(i,new G({color:16711680}))}applyToShader(e,t){this.size=new m().fromArray(t.size.map(i=>typeof i=="number"?i:1)),e.uEmitterSize.value=this.size}dispose(){this.positionsTexture.dispose(),this.directionsTexture.dispose()}};function f(e){let t={...e},i=ie.defaultData;t.forceFieldObjectId&&(t.colliderEntityId=t.forceFieldObjectId);let s={...i.shape,...t.shape},n={...i.renderMaterial,...t.renderMaterial};return{...i,...t,shape:s,renderMaterial:n}}var V=class extends Z{constructor(){super(...arguments),this.users=0}static acquire(e){let t=this.byImage.get(e);return t||(t=new V(e),t.needsUpdate=!0,this.byImage.set(e,t)),t.users++,t}release(){--this.users===0&&(V.byImage.delete(this.image),this.dispose())}},H=V;H.byImage=new WeakMap;var ye=class extends se{constructor(e,t){var s;super(),this.type="ParticleEmitter",this.debugMode=!1,this.worldSpace=!0,this.rootObject=null,this.gpuCompute=null,this.positionSimRT=null,this.velocitySimRT=null,this.emissionRateSimRT=null,this.emitterShape=void 0,this.isEmitting=!1,this.hasBeenReset=!1,this.emittedParticlesAmount=0,this.lastEmitTime=0,this.globalTime=0,this.targetFPS=60,this.previousRatio=1,this.lerpFactor=.4,this.particlesAmount=0,this.noiseStrength=0,this.noiseScale=0,this.isBillboardBased=!0,this.simFeaturesDefinition={USE_COLLIDER:!1,USE_ATTRACTOR:!1,USE_VORTEX:!1,USE_SPHERE_COLLIDER:!1,USE_BOX_COLLIDER:!1,USE_FORCE_LOCAL_SPACE:!1,USE_NORMALS:!1,USE_CURL_NOISE:!0,USE_SIMPLEX_NOISE:!1,USE_FBM_NOISE:!1},this.textureRequestId=0,this.currentWorldPosition=new m,this.systemQuaternion=new Q,this.worldGravity=new m(0,0,0),this.directionAxis=new m(0,0,0),this.colliderV3=new m(0,0,0),this.colliderQuaternion=new Q(0,0,0,1),this.matrixAutoUpdate=!0,this.renderer=e,this.system=t,this.shared=t.context.shared;let i=t.data;this.material=E(e)?((s=N())==null?void 0:s.createMaterial(i.renderMaterial,t.context))??C().createMaterial(i.renderMaterial,t.context):C().createMaterial(i.renderMaterial,t.context),this.material.uniforms={uSize:{value:0},uSizeEnd:{value:0},uColor:{value:i.renderMaterial.color},uColor2:{value:i.renderMaterial.color2},uPosition:{value:new m(0,0,0)},uEmissionData:{value:new m(0,0,0)},uTexture:{value:this.defaultTexture},uWorldOffset:{value:new m(0,0,0)},uWorldQuaternion:{value:new z(0,0,0,1)},uRandScaleFactor:{value:i.randomScale??0},uRandRotationFactor:{value:i.randomRotation??0},uRotation:{value:i.renderMaterial.spriteRotation[0]??0},uRotationEnd:{value:i.renderMaterial.spriteRotation[1]??0}}}setTexture(e,t){let i=++this.textureRequestId,s=n=>{var a,o;if(i!==this.textureRequestId||((a=this.spriteTexture)==null?void 0:a.image)===n)return;let r=H.acquire(n);e.uTexture.value=r,(o=this.spriteTexture)==null||o.release(),this.spriteTexture=r,this.material.needsUpdate=!0,this.shared.requestRender()};if(typeof t=="string"){let n=this.shared.image(t),r=()=>{n.loaded&&s(n.img)};n.loaded?r():n.loadPromise.then(r)}else{let n=new Image;n.onload=()=>s(n),n.src=ne(t.data)}}updateGeometryAttributes(e,t){let i=t>=32?new Float32Array(t*t*2):function(n){let r=new Float32Array(n*n*2);if(n===1)return r;for(let a=0;a<n;a++)for(let o=0;o<n;o++){let u=a*n+o;r[2*u+0]=a/(n-1),r[2*u+1]=o/(n-1)}return r}(t),s=new re(i,2);e.geometry.setAttribute("ref",s),E(this.renderer)&&e.geometry.setAttribute("particleRef",s)}applyWorldSpace(){if(!(this.system.started&&this.worldSpace&&this.positionSimRT&&this.velocitySimRT))return;let e=this.system;e.getWorldQuaternion(this.systemQuaternion),this.systemQuaternion.invert(),e.getWorldPosition(this.currentWorldPosition),this.material.uniforms.uWorldOffset.value=this.currentWorldPosition,this.material.uniforms.uWorldQuaternion.value.copy(this.systemQuaternion.normalize()),this.positionSimRT.material.uniforms.uWorldOffset.value=this.currentWorldPosition,this.systemQuaternion.invert(),this.positionSimRT.material.uniforms.uWorldQuaternion.value.copy(this.systemQuaternion.normalize()),this.velocitySimRT.material.uniforms.uWorldQuaternion.value.copy(this.systemQuaternion.normalize())}update(e,t){var a;if(!this.gpuCompute||!this.positionSimRT||!this.velocitySimRT||!this.emissionRateSimRT||this.hasBeenReset)return;if(this.checkIfAllParticlesAreDead()&&!this.hasBeenReset)return void this.reset();this.applyWorldSpace(),this.globalTime=e,this.positionSimRT.material.uniforms.uTime.value=e,this.emissionRateSimRT.material.uniforms.uTime.value=e;let i=1e3/t,s=this.targetFPS/i,n=this.previousRatio+(s-this.previousRatio)*this.lerpFactor;this.positionSimRT.material.uniforms.uFPSRatio.value=n,this.previousRatio=n;let r=this.isEmitting?this.GoEmitSomeParticles(e,this.system.data.birthRatePerSec):0;if(this.emissionRateSimRT.material.uniforms.uLastIndexEmitted.value=this.emittedParticlesAmount,this.emissionRateSimRT.material.uniforms.uParticlesToEmit.value=r,this.drawRows&&this.rootObject){let o=this.rootObject.geometry.getAttribute("ref"),u=this.drawRows.update(o.array,this.emittedParticlesAmount,r,e,this.positionSimRT.material.uniforms.uMaxLifeTime.value);u!==void 0&&(this.setDrawCount(this.rootObject,u),u>0&&(o.clearUpdateRanges(),o.addUpdateRange(0,2*u),o.needsUpdate=!0))}this.material.uniforms.uPosition.value=(a=this.gpuCompute.getCurrentRenderTarget(this.positionSimRT))==null?void 0:a.texture,this.system.colliderEntities.length>0&&this.renderColliders(),this.gpuCompute.compute()}renderColliders(){if(!this.velocitySimRT)return;let e=this.system.colliderEntities[0],t=this.simFeaturesDefinition.USE_COLLIDER||this.simFeaturesDefinition.USE_ATTRACTOR||this.simFeaturesDefinition.USE_VORTEX;if(e.destroyedInAction&&t&&this.init(f({...this.system.data,colliderEntityId:null})),!e||e.destroyedInAction)return;e.getWorldPosition(this.colliderV3),this.colliderV3.y===0&&(this.colliderV3.y=1e-4),this.velocitySimRT.material.uniforms.uColliderPos.value.copy(this.colliderV3);let i=e.data.size;this.colliderV3.fromArray(i),this.velocitySimRT.material.uniforms.uColliderSize.value.copy(this.simFeaturesDefinition.USE_SPHERE_COLLIDER?this.colliderV3.multiplyScalar(.5):this.colliderV3),e.getWorldQuaternion(this.colliderQuaternion),this.velocitySimRT.material.uniforms.uColliderQuaternion.value.copy(this.colliderQuaternion.normalize()),this.velocitySimRT.material.uniforms.uColliderQuaternionInvert.value.copy(this.colliderQuaternion.normalize().invert())}updateState(e){e.renderMaterial&&this.updateMaterialState(e.renderMaterial),this.updateParticleState(e)}updateVariableState(e,t){if(!this.velocitySimRT||!this.positionSimRT)return;t[2]==="size"&&this.material.updateState({size:[e,this.material.uniforms.uSizeEnd.value]}),t[2]==="sizeEnd"&&this.material.updateState({size:[this.material.uniforms.uSize.value,e]});let i=(s,n)=>{let r=[...this.system.data.shape.size];r[s]=n,this.updateParticleState({shape:{...this.system.data.shape,size:r}})};t[2]==="shape_size_0"&&i(0,e),t[2]==="shape_size_1"&&i(1,e),t[2]==="shape_size_2"&&i(2,e),t[2]==="speed"&&(this.velocitySimRT.material.uniforms.uSpeed.value=e/10),t[2]==="gravity"&&this.worldGravity.set(0,e/100,0),t[2]==="noiseStrength"&&(this.noiseStrength=e,this.velocitySimRT.material.uniforms.uNoiseStrength.value=this.noiseStrength),t[2]==="noiseScale"&&(this.noiseScale=e,this.velocitySimRT.material.uniforms.uNoiseScale.value=this.noiseScale),t[2]==="direction_x"&&(this.directionAxis=this.getDirectionAxis([Number(e),this.system.data.direction[1],this.system.data.direction[2]])),t[2]==="direction_y"&&(this.directionAxis=this.getDirectionAxis([this.system.data.direction[0],Number(e),this.system.data.direction[2]])),t[2]==="direction_z"&&(this.directionAxis=this.getDirectionAxis([this.system.data.direction[0],this.system.data.direction[1],Number(e)]))}updateMaterialState(e){this.material.updateState({...e,size:e.size?[Number(this.shared.getVariable(e.size[0],[this.uuid,"particles","size"])),Number(this.shared.getVariable(e.size[1],[this.uuid,"particles","sizeEnd"]))]:[0,0]}),e.texture&&(this.setTexture(this.material.uniforms,e.texture),this.material.needsUpdate=!0)}updateParticleState(e){var t,i,s;if((!this.gpuCompute||this.shouldReInitGPUCompute(e))&&this.init(f(this.system.data)),this.positionSimRT&&this.velocitySimRT){if(e.life!==void 0&&(this.positionSimRT.material.uniforms.uMaxLifeTime.value=e.life),e.speed!==void 0&&(this.velocitySimRT.material.uniforms.uSpeed.value=Number(this.shared.getVariable(e.speed,[this.uuid,"particles","speed"]))/10),e.collisionBounce!==void 0&&(this.velocitySimRT.material.uniforms.uBounce.value=e.collisionBounce),e.noiseStrength!==void 0&&(this.noiseStrength=Number(this.shared.getVariable(e.noiseStrength,[this.uuid,"particles","noiseStrength"])),this.velocitySimRT.material.uniforms.uNoiseStrength.value=this.noiseStrength),e.noiseScale!==void 0&&(this.noiseScale=Number(this.shared.getVariable(e.noiseScale,[this.uuid,"particles","noiseScale"])),this.velocitySimRT.material.uniforms.uNoiseScale.value=this.noiseScale),e.noiseSeed!==void 0&&(this.velocitySimRT.material.uniforms.uNoiseSeed.value=e.noiseSeed),e.randomMass!==void 0&&(this.velocitySimRT.material.uniforms.uRandomMassFactor.value=e.randomMass),((t=e.renderMaterial)==null?void 0:t.size)!==void 0){let n=this.shared.getVariable(e.renderMaterial.size[0],[this.uuid,"particles","size"]);this.velocitySimRT.material.uniforms.particleSize.value=Number(n)}if(((i=e.renderMaterial)==null?void 0:i.spriteRotation)!==void 0&&(this.material.uniforms.uRotation.value=e.renderMaterial.spriteRotation[0],this.material.uniforms.uRotationEnd.value=e.renderMaterial.spriteRotation[1]),e.shape!==void 0){let n=e.shape.size??this.system.data.shape.size,r=[Number(this.shared.getVariable(n[0],[this.uuid,"particles","shape_size_0"])),Number(this.shared.getVariable(n[1],[this.uuid,"particles","shape_size_1"])),Number(this.shared.getVariable(n[2],[this.uuid,"particles","shape_size_2"]))],a={...f(this.system.data).shape,size:r};(s=this.emitterShape)==null||s.applyToShader(this.positionSimRT.material.uniforms,a)}if(e.gravity!==void 0&&(this.worldGravity.set(0,Number(this.shared.getVariable(this.system.data.gravity,[this.uuid,"particles","gravity"]))/100,0),this.velocitySimRT.material.uniforms.uGravity={value:this.worldGravity}),e.direction!==void 0){let n=this.getDirectionFromVariable(e.direction);this.directionAxis=this.getDirectionAxis(n),this.velocitySimRT.material.uniforms.uDirectionsAxis.value=this.directionAxis}e.randomRotation!==void 0&&(this.material.uniforms.uRandRotationFactor.value=e.randomRotation),e.randomScale!==void 0&&(this.material.uniforms.uRandScaleFactor.value=e.randomScale)}}updateForceFieldParameters(e){!this.velocitySimRT||(e.forceIntensity!==void 0&&(this.velocitySimRT.material.uniforms.uForceIntensity.value=e.forceIntensity),e.forceDambing!==void 0&&(this.velocitySimRT.material.uniforms.uForceDamping.value=e.forceDambing))}getDirectionAxis(e){let t=[Number(e[0])*D.DEG2RAD,Number(e[1])*D.DEG2RAD,Number(e[2])*D.DEG2RAD],i=new ae(t[0],t[1],t[2],"XYZ");return this.directionAxis.set(0,1,0).applyEuler(i).normalize(),this.velocitySimRT&&(this.velocitySimRT.material.uniforms.uDirectionsAxis.value=this.directionAxis),this.directionAxis}shouldReInitGPUCompute(e){let{birthRatePerSec:t,rootObjectType:i,colliderEntityId:s,shape:n,emitTimeDuration:r,emitTimeCycle:a,life:o,directionMode:u,noiseType:h}=e;return t!==void 0||i!==void 0||s||s===null||a!==void 0||n!==void 0||o!==void 0||r!==void 0||u!==void 0||h!==void 0}init(e){var g,T,p;if(this.disposeSimulation(),this.particlesAmount=this.getMaxParticlesAmount({birthRatePerSecond:e.birthRatePerSec,particleMaxLifeTime:e.life,loopDuration:e.emitTimeCycle==="infinity"?0:e.emitTimeDuration}),this.particlesAmount>1e5&&(console.warn("The maximum number of particles is limited to 100000."),this.particlesAmount=1e5),this.emitterShape=this.createShape(e.shape,this.particlesAmount),!this.emitterShape||!Number.isFinite((g=this.emitterShape.positionsTexture.image.data)==null?void 0:g[0]))return(T=this.emitterShape)==null||T.dispose(),this.emitterShape=void 0,void(this.shapeRetry=setTimeout(()=>{this.updateParticleState(f(this.system.data)),this.gpuCompute&&this.shared.requestRender()},100));let t=this.updateSimulationDefinition(e),i=E(this.renderer)?N().createComputation(this.emitterShape.textureSize,this.emitterShape.textureSize,this.renderer,this.simFeaturesDefinition):C().createComputation(this.emitterShape.textureSize,this.emitterShape.textureSize,this.renderer),s=i.addVariable("uCurrentPosition",t+`



uniform sampler2D uOriginalPosition;
uniform float uTime;
uniform float uSpeed;     
uniform vec3 uWorldOffset;    
uniform vec4 uWorldQuaternion;
uniform float uMaxLifeTime;
uniform vec3 uEmitterSize;
uniform float uFPSRatio;     

float random (vec2 st) {
    return fract(sin(dot(st.xy,
        vec2(12.9898,78.233)))*
        43758.5453123);
}
vec3 applyQuaternionToVector( vec4 q, vec3 v ){
    return v + 2.0 * cross( q.xyz, cross( q.xyz, v ) + q.w * v );
}

vec3 applyForce(vec3 force, float mass) {
    vec3 acceleration = force / mass;
    
    return acceleration;
  }
  

void main() {
    vec2 vUv = gl_FragCoord.xy / resolution.xy;
    vec3 position = texture2D( uCurrentPosition, vUv ).xyz;
    float currentLife = texture2D( uCurrentPosition, vUv ).w;   
    float isSpawning = texture2D( uCurrentEmissionRate, vUv ).r;        
    float isActive = texture2D( uCurrentEmissionRate, vUv ).g;          
    float timeStart = texture2D( uCurrentEmissionRate, vUv ).b;         
    vec3 originalPosition = ((texture2D( uOriginalPosition, vUv ).xyz) * uEmitterSize);
    vec3 velocity = texture2D( uCurrentVelocity, vUv ).xyz;
    float collisionFlag = texture2D( uCurrentVelocity, vUv ).w;             
    float lifeTime = uMaxLifeTime;

    
    
    float isColliding = step(0.5, collisionFlag); 
    float bounceOffset = 3.0 * isColliding; 
    vec3 collisionAdjustedVelocity = velocity * (1.0 + bounceOffset);

    
    vec3 fpsVelocity = velocity * min(uFPSRatio, 5.0);
    position += mix(fpsVelocity, collisionAdjustedVelocity, isColliding);

    
    
    
    vec3 newPosition = applyQuaternionToVector(uWorldQuaternion, originalPosition) + uWorldOffset;
    originalPosition = mix(originalPosition, newPosition, isSpawning);
    position = mix(position, originalPosition, isSpawning);;
    timeStart = mix(timeStart, uTime, isSpawning);

    
    float timeLeft = max(lifeTime - (uTime - timeStart), 0.0);
    float life_Normalize = timeLeft / lifeTime;

    
    vec4 activeColor = vec4(position, life_Normalize);
    
    gl_FragColor = mix(vec4(0.0), activeColor, isActive);

}
`,this.emitterShape.positionsTexture),n=i.addVariable("uCurrentVelocity",t+`



uniform sampler2D uOriginalPosition;
uniform sampler2D uDirections;     
uniform vec3 uDirectionsAxis;
uniform vec4 uWorldQuaternion;
uniform vec3 uGravity;        
uniform float uNoiseStrength;     
uniform float uNoiseScale;        
uniform float uNoiseSeed;         
uniform float particleSize;
uniform float uSpeed;     
uniform float uRandomMassFactor;


uniform vec3 uColliderPos;                
uniform vec3 uColliderSize;               
uniform vec4 uColliderQuaternion;         
uniform vec4 uColliderQuaternionInvert;   
uniform float uBounce;                    
uniform float uForceDamping;
uniform float uForceIntensity;




    vec3 mod289(vec3 x) {
      return x - floor(x * (1.0 / 289.0)) * 289.0;
    }
    
    vec4 mod289(vec4 x) {
    return x - floor(x * (1.0 / 289.0)) * 289.0;
    }
    
    vec4 permute(vec4 x) {
        return mod289(((x*34.0)+1.0)*x);
    }
    
    vec4 taylorInvSqrt(vec4 r)
    {
    return 1.79284291400159 - 0.85373472095314 * r;
    }
    
    vec3 fade(vec3 t) {
  return t*t*t*(t*(t*6.0-15.0)+10.0);
}

    float snoise(vec3 v)
    {
    const vec2  C = vec2(1.0/6.0, 1.0/3.0) ;
    const vec4  D = vec4(0.0, 0.5, 1.0, 2.0);
    vec3 i  = floor(v + dot(v, C.yyy) );
    vec3 x0 =   v - i + dot(i, C.xxx) ;
    vec3 g = step(x0.yzx, x0.xyz);
    vec3 l = 1.0 - g;
    vec3 i1 = min( g.xyz, l.zxy );
    vec3 i2 = max( g.xyz, l.zxy );
    vec3 x1 = x0 - i1 + C.xxx;
    vec3 x2 = x0 - i2 + C.yyy; 
    vec3 x3 = x0 - D.yyy;      
    
    
    i = mod289(i);
    vec4 p = permute( permute( permute(
                i.z + vec4(0.0, i1.z, i2.z, 1.0 ))
              + i.y + vec4(0.0, i1.y, i2.y, 1.0 ))
              + i.x + vec4(0.0, i1.x, i2.x, 1.0 ));
    
    
    
    float n_ = 0.142857142857; 
    vec3  ns = n_ * D.wyz - D.xzx;
    
    vec4 j = p - 49.0 * floor(p * ns.z * ns.z);  
    
    vec4 x_ = floor(j * ns.z);
    vec4 y_ = floor(j - 7.0 * x_ );    
    
    vec4 x = x_ *ns.x + ns.yyyy;
    vec4 y = y_ *ns.x + ns.yyyy;
    vec4 h = 1.0 - abs(x) - abs(y);
    
    vec4 b0 = vec4( x.xy, y.xy );
    vec4 b1 = vec4( x.zw, y.zw );
    
    vec4 s0 = floor(b0)*2.0 + 1.0;
    vec4 s1 = floor(b1)*2.0 + 1.0;
    vec4 sh = -step(h, vec4(0.0));
    
    vec4 a0 = b0.xzyw + s0.xzyw*sh.xxyy ;
    vec4 a1 = b1.xzyw + s1.xzyw*sh.zzww ;
    
    vec3 p0 = vec3(a0.xy,h.x);
    vec3 p1 = vec3(a0.zw,h.y);
    vec3 p2 = vec3(a1.xy,h.z);
    vec3 p3 = vec3(a1.zw,h.w);
    
    
    vec4 norm = taylorInvSqrt(vec4(dot(p0,p0), dot(p1,p1), dot(p2, p2), dot(p3,p3)));
    p0 *= norm.x;
    p1 *= norm.y;
    p2 *= norm.z;
    p3 *= norm.w;
    
    
    vec4 m = max(0.6 - vec4(dot(x0,x0), dot(x1,x1), dot(x2,x2), dot(x3,x3)), 0.0);
    m = m * m;
    return 42.0 * dot( m*m, vec4( dot(p0,x0), dot(p1,x1),
                                  dot(p2,x2), dot(p3,x3) ) );
    }
    
    vec3 snoiseVec3( vec3 x ){
    
      float s  = snoise(vec3( x ));
      float s1 = snoise(vec3( x.y - 19.1 , x.z + 33.4 , x.x + 47.2 ));
      float s2 = snoise(vec3( x.z + 74.2 , x.x - 124.5 , x.y + 99.4 ));
      vec3 c = vec3( s , s1 , s2 );
      return c;
    
    }
    
      
    vec3 curlNoise( vec3 p, float seed){
      p += seed;
      const float e = .1;
      vec3 dx = vec3( e   , 0.0 , 0.0 );
      vec3 dy = vec3( 0.0 , e   , 0.0 );
      vec3 dz = vec3( 0.0 , 0.0 , e   );
    
      vec3 p_x0 = snoiseVec3( p - dx );
      vec3 p_x1 = snoiseVec3( p + dx );
      vec3 p_y0 = snoiseVec3( p - dy );
      vec3 p_y1 = snoiseVec3( p + dy );
      vec3 p_z0 = snoiseVec3( p - dz );
      vec3 p_z1 = snoiseVec3( p + dz );
    
      float x = p_y1.z - p_y0.z - p_z1.y + p_z0.y;
      float y = p_z1.x - p_z0.x - p_x1.z + p_x0.z;
      float z = p_x1.y - p_x0.y - p_y1.x + p_y0.x;
    
      const float divisor = 1.0 / ( 2.0 * e );
      return normalize( vec3( x , y , z ) * divisor );
    
    }



float cnoise(vec3 P)
{
  vec3 Pi0 = floor(P); 
  vec3 Pi1 = Pi0 + vec3(1.0); 
  Pi0 = mod289(Pi0);
  Pi1 = mod289(Pi1);
  vec3 Pf0 = fract(P); 
  vec3 Pf1 = Pf0 - vec3(1.0); 
  vec4 ix = vec4(Pi0.x, Pi1.x, Pi0.x, Pi1.x);
  vec4 iy = vec4(Pi0.yy, Pi1.yy);
  vec4 iz0 = Pi0.zzzz;
  vec4 iz1 = Pi1.zzzz;

  vec4 ixy = permute(permute(ix) + iy);
  vec4 ixy0 = permute(ixy + iz0);
  vec4 ixy1 = permute(ixy + iz1);

  vec4 gx0 = ixy0 * (1.0 / 7.0);
  vec4 gy0 = fract(floor(gx0) * (1.0 / 7.0)) - 0.5;
  gx0 = fract(gx0);
  vec4 gz0 = vec4(0.5) - abs(gx0) - abs(gy0);
  vec4 sz0 = step(gz0, vec4(0.0));
  gx0 -= sz0 * (step(0.0, gx0) - 0.5);
  gy0 -= sz0 * (step(0.0, gy0) - 0.5);

  vec4 gx1 = ixy1 * (1.0 / 7.0);
  vec4 gy1 = fract(floor(gx1) * (1.0 / 7.0)) - 0.5;
  gx1 = fract(gx1);
  vec4 gz1 = vec4(0.5) - abs(gx1) - abs(gy1);
  vec4 sz1 = step(gz1, vec4(0.0));
  gx1 -= sz1 * (step(0.0, gx1) - 0.5);
  gy1 -= sz1 * (step(0.0, gy1) - 0.5);

  vec3 g000 = vec3(gx0.x,gy0.x,gz0.x);
  vec3 g100 = vec3(gx0.y,gy0.y,gz0.y);
  vec3 g010 = vec3(gx0.z,gy0.z,gz0.z);
  vec3 g110 = vec3(gx0.w,gy0.w,gz0.w);
  vec3 g001 = vec3(gx1.x,gy1.x,gz1.x);
  vec3 g101 = vec3(gx1.y,gy1.y,gz1.y);
  vec3 g011 = vec3(gx1.z,gy1.z,gz1.z);
  vec3 g111 = vec3(gx1.w,gy1.w,gz1.w);

  vec4 norm0 = taylorInvSqrt(vec4(dot(g000, g000), dot(g010, g010), dot(g100, g100), dot(g110, g110)));
  g000 *= norm0.x;
  g010 *= norm0.y;
  g100 *= norm0.z;
  g110 *= norm0.w;
  vec4 norm1 = taylorInvSqrt(vec4(dot(g001, g001), dot(g011, g011), dot(g101, g101), dot(g111, g111)));
  g001 *= norm1.x;
  g011 *= norm1.y;
  g101 *= norm1.z;
  g111 *= norm1.w;

  float n000 = dot(g000, Pf0);
  float n100 = dot(g100, vec3(Pf1.x, Pf0.yz));
  float n010 = dot(g010, vec3(Pf0.x, Pf1.y, Pf0.z));
  float n110 = dot(g110, vec3(Pf1.xy, Pf0.z));
  float n001 = dot(g001, vec3(Pf0.xy, Pf1.z));
  float n101 = dot(g101, vec3(Pf1.x, Pf0.y, Pf1.z));
  float n011 = dot(g011, vec3(Pf0.x, Pf1.yz));
  float n111 = dot(g111, Pf1);

  vec3 fade_xyz = fade(Pf0);
  vec4 n_z = mix(vec4(n000, n100, n010, n110), vec4(n001, n101, n011, n111), fade_xyz.z);
  vec2 n_yz = mix(n_z.xy, n_z.zw, fade_xyz.y);
  float n_xyz = mix(n_yz.x, n_yz.y, fade_xyz.x); 
  return 2.2 * n_xyz;
}


vec3 fbm_vec3(vec3 p, float frequency, float offset)
{
  return vec3(
    cnoise((p+vec3(offset))*frequency),
    cnoise((p+vec3(offset+20.0))*frequency),
    cnoise((p+vec3(offset-30.0))*frequency)
  );
}


float rand(vec2 co){
    return fract(sin(dot(co, vec2(12.9898, 78.233))) * 43758.5453);
}
vec3 applyQuaternionToVector( vec4 q, vec3 v ){
    return v + 2.0 * cross( q.xyz, cross( q.xyz, v ) + q.w * v );
 } 
vec3 applyForce(vec3 force, float mass) {
  vec3 acceleration = force / mass;
  
  return acceleration;
}

vec4 conjugate(vec4 q) {
  return vec4(q.w, -q.x, -q.y, -q.z);
}


vec3 ellipsoidNormal(vec3 p, vec3 radii) {
  return normalize(p / (radii * radii));
}

float friction = .3;

void main() {
    vec2 vUv = gl_FragCoord.xy / resolution.xy;
    vec3 position = texture2D( uCurrentPosition, vUv ).xyz;
    vec3 originalPosition = texture2D( uOriginalPosition, vUv ).xyz;
    float timeLeft = texture2D( uCurrentPosition, vUv ).w;
    vec3 directions = texture2D( uDirections, vUv ).xyz;    
    vec3 velocity = texture2D( uCurrentVelocity, vUv ).xyz;
    float mass = rand(originalPosition.xy) * 0.5 + 0.5;
    float isSpawning = texture2D( uCurrentEmissionRate, vUv ).x;        
    float isActive = texture2D( uCurrentEmissionRate, vUv ).y;          
    float collisionFlag =texture2D( uCurrentVelocity, vUv ).w;          

    
    mass = (1.0 - (uRandomMassFactor * mass));
    
    if (isActive == 1.0) {
      
      
      
      #ifdef USE_CURL_NOISE
        if (uNoiseScale > 0.0 ) {
          velocity = curlNoise(position * uNoiseScale * .002, uNoiseSeed) * ( uNoiseStrength + 1.0) * .05 * uSpeed;
        }
        
        if (uNoiseStrength > 0.0 && uNoiseScale == 0.0 ) {
          velocity += curlNoise( position, uNoiseSeed)  * uNoiseStrength * 0.05 * uSpeed;
        }
      #endif
      
      #ifdef USE_SIMPLEX_NOISE
        if (uNoiseScale > 0.0 ) {
          velocity = vec3(snoise(position * uNoiseScale * .001) * ( uNoiseStrength + 1.0) * .1);
          velocity *= uSpeed;
        }
        
        if (uNoiseStrength > 0.0 && uNoiseScale == 0.0) {
          velocity += vec3(snoise(position * uNoiseStrength * .001) * .05 * uSpeed);
        }
      #endif
      
      #ifdef USE_FBM_NOISE
        if (uNoiseScale > 0.0 ) {
          velocity = fbm_vec3(position * uNoiseScale * .001, ( uNoiseStrength + 1.0), uNoiseSeed);
          velocity *= uSpeed;
        }
        
        if (uNoiseStrength > 0.0 && uNoiseScale == 0.0 ) {      
          velocity += fbm_vec3(position * uNoiseStrength * .001, ( uNoiseStrength + 1.0), uNoiseSeed) * .1 * uSpeed;
        }
      #endif

      
      
  #ifdef USE_COLLIDER
    float restitution = max(uBounce * 2., .01); 
    
    
    #ifdef USE_SPHERE_COLLIDER       
      
      vec3 radii = uColliderSize;
      
      vec3 relPos = position - uColliderPos;
      
      relPos = applyQuaternionToVector(uColliderQuaternionInvert, relPos);            
      
      vec3 scaledPos = relPos / radii;
      
      float dist = length(scaledPos); 
      
      
      if (dist <= 1. + particleSize / length(radii) && collisionFlag == 0.0) {
          
        vec3 adjustedPos = scaledPos * (1.0 + particleSize / length(radii));          
        
        vec3 normal = ellipsoidNormal(adjustedPos, radii);
        
        normal = applyQuaternionToVector(uColliderQuaternion, normal);
        
        velocity = reflect(velocity, normal) * restitution;

        collisionFlag = 1.0;
      } else {
        collisionFlag = 0.0;
      }
    #endif

    
    
    #ifdef USE_BOX_COLLIDER
      
      vec3 boxHalfSize = uColliderSize / 2.0;
      
      vec3 localPos = applyQuaternionToVector(uColliderQuaternionInvert, position - uColliderPos);      
      
      vec3 localDistance = abs(localPos) - boxHalfSize;
      float distToSurface = max(localDistance.x, max(localDistance.y, localDistance.z));    

      
      if (distToSurface <= particleSize * 0.5 && collisionFlag == 0.0) {      
        
        vec3 normal;
        if (localDistance.x > localDistance.y && localDistance.x > localDistance.z) {
            normal = vec3(sign(localPos.x), 0.0, 0.0);
        } else if (localDistance.y > localDistance.z) {
            normal = vec3(0.0, sign(localPos.y), 0.0);
        } else {
            normal = vec3(0.0, 0.0, sign(localPos.z));
        }            
        
        normal = applyQuaternionToVector(uColliderQuaternion, normal);      
        
        velocity = reflect(velocity, normal) * restitution;
        
        collisionFlag = 1.0;
      } else {
        collisionFlag = 0.0;
      }
    #endif      
  #endif      
  

      
      
  #ifdef USE_ATTRACTOR

      #ifdef USE_SPHERE_COLLIDER      
        
        vec3 radii = uColliderSize;
        
        vec3 relPos = position - uColliderPos;
        
        relPos = applyQuaternionToVector(uColliderQuaternionInvert, relPos);            
        
        vec3 scaledPos = relPos / radii;
        
        float distToSurface = length(scaledPos); 
        float insideCheck = 1.0;

      #endif


      #ifdef USE_BOX_COLLIDER
        
        vec3 boxHalfSize = uColliderSize / 2.0;
        
        vec3 localPos = applyQuaternionToVector(uColliderQuaternionInvert, position - uColliderPos);      
        vec3 localDistance = abs(localPos) - boxHalfSize;
        float distToSurface = max(localDistance.x, max(localDistance.y, localDistance.z));
        float insideCheck = particleSize;
      #endif      
  
      
      #ifdef USE_FORCE_LOCAL_SPACE
        if (distToSurface <= insideCheck ) {    
            
            #ifdef USE_SPHERE_COLLIDER      
              float attractorStrength = (1.0 - distToSurface ) * uForceIntensity; 
            #endif

            #ifdef USE_BOX_COLLIDER
              float attractorStrength = max((1.0 - insideCheck / distToSurface), 0.) * uForceIntensity; 
              #endif

            float attractorDamping = uForceDamping;  
          
            
            vec3 attractorRadii = uColliderSize;
            
            vec3 relPos = position - uColliderPos;
            
            relPos = applyQuaternionToVector(uColliderQuaternionInvert, relPos);            
            
            vec3 scaledPos = relPos / attractorRadii;

            
            float attractorRadius = length(scaledPos);
            
            vec3 relativePosition = position - uColliderPos;
            
            vec3 attractorForce = normalize(relativePosition) * attractorStrength;
            
            velocity -= attractorForce;
            
            velocity *= attractorDamping;
        }
      #else 
            
            vec3 relativePosition = position - uColliderPos;
            
            vec3 attractorForce = normalize(relativePosition) * uForceIntensity;
            
            velocity -= attractorForce;
            
            velocity *= uForceDamping;
      #endif    
  #endif      
  
      
      
  #ifdef USE_VORTEX
    
    vec3 boxHalfSize = uColliderSize / 2.0;
    
    vec3 localPos = applyQuaternionToVector(uColliderQuaternionInvert, position - uColliderPos);      
    vec3 localDistance = abs(localPos) - boxHalfSize;
    float distToSurface = max(localDistance.x, max(localDistance.y, localDistance.z));

    
    if (distToSurface <= particleSize) {
      float vortexStrength = uForceIntensity;
      vec3 localTopCenter = vec3(0.0, 0., 0.0);

      
      vec3 vortexCenter = uColliderPos + applyQuaternionToVector(uColliderQuaternion, localTopCenter);
      
      vec3 vortexVector = vortexCenter - position;

      
      
      vec3 upVector = vec3(0.0, 1.0, 0.01);
      vec3 rotationAxis = cross(upVector, applyQuaternionToVector(uColliderQuaternion, vortexVector));
      rotationAxis = normalize(rotationAxis);

      
      float rotationSpeed = length(vortexVector * vortexStrength * 3.0) ; 

      vec3 rotationVelocity = rotationAxis * rotationSpeed;
      
      velocity = rotationVelocity * 0.005 ;

      
      
      
      vec3 originDirection = applyQuaternionToVector(uWorldQuaternion, directions);
      velocity += applyForce( originDirection * uSpeed * (1. - uForceDamping) , mass * .5);
    }
  #endif      

    } 
    

    
    
    
    #ifdef USE_NORMALS
      velocity = mix(velocity, applyQuaternionToVector(uWorldQuaternion, directions) * uSpeed, isSpawning);
    #else
      velocity = mix(velocity, applyQuaternionToVector(uWorldQuaternion, uDirectionsAxis) * uSpeed, isSpawning);    
    #endif
    
    
    velocity += applyForce(uGravity, mass * .5) * (1.0 - collisionFlag);

    gl_FragColor = vec4(velocity, collisionFlag);
}
`,this.emitterShape.directionsTexture),r=i.addVariable("uCurrentEmissionRate",`




uniform sampler2D uIndex; 
uniform float uLastIndexEmitted; 
uniform float uParticlesToEmit; 
uniform float uTime;

void main() {
    vec2 vUv = gl_FragCoord.xy / resolution.xy;
    float particleIndex = texture(uIndex, vUv).x;
    float timeLeft = texture2D( uCurrentPosition, vUv ).w;
    float isActive = texture2D( uCurrentEmissionRate, vUv ).g;    
    float timeStart = texture2D( uCurrentEmissionRate, vUv ).b;


    
    

    
    
    
    
    
    
    
    
    
    
    
    
    
    
    
    
    float emitLowerBound = step(uLastIndexEmitted, particleIndex);
    float emitUpperBound = step(particleIndex, uLastIndexEmitted + uParticlesToEmit - 1.0);
    float emitParticle = emitLowerBound * emitUpperBound; 

    
    timeStart = mix(timeStart, uTime, emitParticle);
    gl_FragColor = vec4(emitParticle, mix(isActive, 1.0, emitParticle), timeStart, 1.0);


}
`,(a=this.emitterShape.textureSize,w(new Float32Array(4*a*a),a)));var a;i.setVariableDependencies(s,[s,n,r]),i.setVariableDependencies(n,[s,n,r]),i.setVariableDependencies(r,[s,n,r]);let o=function({size:x}){let U=new Float32Array(4*x*x);for(let R=0;R<x*x;R++)U[4*R]=R;return w(U,x)}({size:this.emitterShape.textureSize}),u={uOriginalPosition:{value:this.emitterShape.positionsTexture},uWorldOffset:{value:new m(0,0,0)},uWorldQuaternion:{value:new z(0,0,0,1)},uTime:{value:0},uFPSRatio:{value:1},uMaxLifeTime:{value:e.life},uEmitterSize:{value:new m(Number(this.shared.getVariable(e.shape.size[0],[this.uuid,"particles","shape_size_0"])),Number(this.shared.getVariable(e.shape.size[1],[this.uuid,"particles","shape_size_1"])),Number(this.shared.getVariable(e.shape.size[2],[this.uuid,"particles","shape_size_2"])))},particleSize:{value:0}};s.material.uniforms=u;let h=this.getDirectionFromVariable(e.direction);this.directionAxis=this.getDirectionAxis(h),this.worldGravity.set(0,Number(this.shared.getVariable(this.system.data.gravity,[this.uuid,"particles","gravity"]))/100,0),this.noiseStrength=Number(this.shared.getVariable(e.noiseStrength,[this.uuid,"particles","noiseStrength"])),this.noiseScale=Number(this.shared.getVariable(e.noiseScale,[this.uuid,"particles","noiseScale"]));let l=e.colliderEntityId&&this.system.getColliderData(e.colliderEntityId),d={uOriginalPosition:{value:this.emitterShape.positionsTexture},uDirections:{value:this.emitterShape.directionsTexture},uDirectionsAxis:{value:this.directionAxis},uWorldQuaternion:{value:new z(0,0,0,1)},uColliderPos:{value:new m(0,0,0)},uColliderSize:{value:new m(0,0,0)},uForceIntensity:{value:l?l.forceIntensity:0},uForceDamping:{value:l?l.forceDambing:0},uColliderQuaternion:{value:new z(0,0,0,1)},uColliderQuaternionInvert:{value:new z(0,0,0,1)},particleSize:{value:0},uGravity:{value:this.worldGravity},uNoiseStrength:{value:this.noiseStrength},uNoiseScale:{value:this.noiseScale},uNoiseSeed:{value:e.noiseSeed},uRandomMassFactor:{value:e.randomMass},uBounce:{value:e.collisionBounce},uSpeed:{value:Number(this.shared.getVariable(e.speed,[this.uuid,"particles","speed"]))/10}};n.material.uniforms=d;let v={uIndex:{value:o},uTime:{value:0},uLastIndexEmitted:{value:0},uParticlesToEmit:{value:0}};r.material.uniforms=v;let y=[Number(this.shared.getVariable(e.shape.size[0],[this.uuid,"particles","shape_size_0"])),Number(this.shared.getVariable(e.shape.size[1],[this.uuid,"particles","shape_size_1"])),Number(this.shared.getVariable(e.shape.size[2],[this.uuid,"particles","shape_size_2"]))],b={...f(this.system.data).shape,size:y};this.emitterShape.applyToShader(s.material.uniforms,b),i.init(),this.gpuCompute=i,this.positionSimRT=s,this.velocitySimRT=n,this.emissionRateSimRT=r,this.material.uniforms.uPosition.value=(p=i.getCurrentRenderTarget(s))==null?void 0:p.texture,this.rootObject=this.createPrimaryEmitter(this.emitterShape.textureSize);let S=this.emitterShape.textureSize;this.drawRows=S>=32?new ve(S):void 0,this.drawRows&&this.setDrawCount(this.rootObject,0),this.add(this.rootObject),this.material.needsUpdate=!0}getDirectionFromVariable(e){return[Number(this.shared.getVariable(e[0],[this.uuid,"particles","direction_x"])),Number(this.shared.getVariable(e[1],[this.uuid,"particles","direction_y"])),Number(this.shared.getVariable(e[2],[this.uuid,"particles","direction_z"]))]}updateSimulationDefinition(e){if(this.simFeaturesDefinition.USE_COLLIDER=!1,this.simFeaturesDefinition.USE_ATTRACTOR=!1,this.simFeaturesDefinition.USE_VORTEX=!1,this.simFeaturesDefinition.USE_SPHERE_COLLIDER=!1,this.simFeaturesDefinition.USE_BOX_COLLIDER=!1,this.simFeaturesDefinition.USE_FORCE_LOCAL_SPACE=!1,this.simFeaturesDefinition.USE_NORMALS=!1,this.simFeaturesDefinition.USE_CURL_NOISE=!1,this.simFeaturesDefinition.USE_SIMPLEX_NOISE=!1,this.simFeaturesDefinition.USE_FBM_NOISE=!1,e.colliderEntityId&&this.system.colliderEntities.length>0){let i=this.system.getColliderData(e.colliderEntityId);switch(i==null?void 0:i.forceType){case"attractor":this.simFeaturesDefinition.USE_ATTRACTOR=!0;break;case"collider":this.simFeaturesDefinition.USE_COLLIDER=!0;break;case"vortex":this.simFeaturesDefinition.USE_VORTEX=!0}let s=i==null?void 0:i.colliderType;s==="sphere"&&(this.simFeaturesDefinition.USE_SPHERE_COLLIDER=!0),s==="box"&&(this.simFeaturesDefinition.USE_BOX_COLLIDER=!0),(i==null?void 0:i.forceRange)==="helper"&&(this.simFeaturesDefinition.USE_FORCE_LOCAL_SPACE=!0)}e.directionMode==="normals"&&(this.simFeaturesDefinition.USE_NORMALS=!0),e.noiseType==="curl"&&(this.simFeaturesDefinition.USE_CURL_NOISE=!0),e.noiseType==="simplex"&&(this.simFeaturesDefinition.USE_SIMPLEX_NOISE=!0),e.noiseType==="fbm"&&(this.simFeaturesDefinition.USE_FBM_NOISE=!0);let t="";for(let[i,s]of Object.entries(this.simFeaturesDefinition))s&&(t+=`#define ${i}
`);return t}createShape(e,t){let i=new m(Number(this.shared.getVariable(e.size[0],[this.uuid,"particles","shape_size_0"])),Number(this.shared.getVariable(e.size[1],[this.uuid,"particles","shape_size_1"])),Number(this.shared.getVariable(e.size[2],[this.uuid,"particles","shape_size_2"])));if(e.type==="MeshEmitterShape"){let s=e.fromMeshId,n=s?this.system.context.scene.find(s):void 0;if(!(n instanceof I))return new F(i,t,"SphereEmitterShape");let r=n.geometry,a=r==null?void 0:r.getAttribute("position");return!a||(r.index??a).count<3?void 0:new F(i,t,e.type,n)}return new F(i,t,e.type)}setDrawCount(e,t){if(this.drawnSlots!==t){for(let i=e.parent;i;i=i.parent){let s=i;s.isBundleGroup&&(s.version=(s.version??0)+1)}e instanceof P?e.count=t:e.geometry.instanceCount=t}}get drawnSlots(){let e=this.rootObject;return e instanceof P?e.count:(e==null?void 0:e.geometry.instanceCount)??0}createPrimaryEmitter(e){let t,i=e*e,s=new X(1,1,1);if(E(this.renderer)){let n=new oe;n.setIndex(s.index);for(let[r,a]of Object.entries(s.attributes))n.setAttribute(r,a);n.instanceCount=i,t=new I(n,this.material)}else t=new P(s,this.material,i);return t.renderOrder=1,this.updateGeometryAttributes(t,e),this.material.needsUpdate=!0,t.onBeforeRender=()=>{this.applyWorldSpace()},t}getMaxParticlesAmount({birthRatePerSecond:e,particleMaxLifeTime:t,loopDuration:i=0}){return Math.ceil(e*(t+i))}disposeSimulation(){var e,t;clearTimeout(this.shapeRetry),this.rootObject&&(this.rootObject.removeFromParent(),this.rootObject instanceof P&&this.rootObject.dispose(),this.rootObject.geometry.dispose(),this.rootObject=null),(e=this.emissionRateSimRT)==null||e.material.uniforms.uIndex.value.dispose(),(t=this.gpuCompute)==null||t.dispose(),this.gpuCompute=null,this.positionSimRT=this.velocitySimRT=this.emissionRateSimRT=null,this.emitterShape=void 0}dispose(){var e;this.textureRequestId++,this.disposeSimulation(),(e=this.spriteTexture)==null||e.release(),this.spriteTexture=void 0,this.material.nodeMaterialDispose()}GoEmitSomeParticles(e,t){let i=e-this.lastEmitTime,s=1/t;if(i>=s){let n=Math.max(1,Math.floor(i/s));return this.lastEmitTime=e,this.emittedParticlesAmount+n>this.particlesAmount&&(this.emittedParticlesAmount=0),this.emittedParticlesAmount+=n,n}return 0}checkIfAllParticlesAreDead(){return this.lastEmitTime+this.system.data.life+1<this.globalTime}reset(){this.hasBeenReset=!0,this.lastEmitTime=0,this.emittedParticlesAmount=0,this.gpuCompute&&this.init(f(this.system.data))}startEmitting(e){this.isEmitting=!0,this.hasBeenReset=!1,this.lastEmitTime=e}stopEmitting(){this.isEmitting=!1}};function j(e){return typeof e.identity=="string"?e.identity:e.identity[e.identity.length-1]}var Se=class extends J{constructor(e,t,i){super(e,t),this.type="ParticleSystem",this.isParticleSystem=!0,this.geometry=new ee,this.material=new G({colorWrite:!1}),this.actualTime=0,this.currentLoopTime=0,this.started=!1,this.stopped=!1,this.timeoutId=void 0,this.isFrozen=!1,this.isIdle=!0,this.emitter=null,this.colliderEntities=[],this.renderer=null,this.isPreWarm=!1,this._hasOnAfterRenderBeenCalled=!1,this.onAfterRender=s=>{s.warmupInFlight||this._hasOnAfterRenderBeenCalled||(this._hasOnAfterRenderBeenCalled=!0,this.emitter||this.init(s))},this.context=i,this.data={...t,...f(t)},this.geometry.setAttribute("position",new te([],3)),this.frustumCulled=!1}init(e){this.renderer=e,this.emitter=new ye(e,this),this.add(this.emitter),this.updateParticleState(this.data)}update(e){if(!this.isVisiblyAnimating)return;this.actualTime+=e,this.stopped||(this.currentLoopTime+=e);let t=this.data.emitTimeCycle==="one_time";if((this.data.emitTimeCycle==="loop"||t)&&this.currentLoopTime>1e3*this.data.emitTimeDuration&&(this.stopped||(this.stop(),t||this.start(1e3*this.data.emitTimeDelay))),this.emitter&&this.started){let i=this.actualTime/1e3;this.emitter.update(i,e)}this.scale.set(1,1,1),this.updateMatrix()}isReady(){return this.emitter!==null}get isVisiblyAnimating(){var e;return((e=this.emitter)==null?void 0:e.gpuCompute)!=null&&this.started&&!this.isFrozen&&!this.isIdle&&!(this.stopped&&this.emitter.hasBeenReset)}dispose(){var e,t;clearTimeout(this.timeoutId),(e=this.emitter)==null||e.dispose(),(t=this.emitter)==null||t.removeFromParent(),this.emitter=null,this.geometry.dispose(),this.material.dispose(),super.dispose()}hasCollider(e){return this.colliderEntities.some(t=>j(t)===e)}getColliderData(e){let t=this.colliderEntities.find(i=>j(i)===e);return t?t.data:null}updateByPatchedOp(e,t,i){super.updateByPatchedOp(e,t,i),M(e.path,["renderMaterial"])&&this.updateParticleState({renderMaterial:{...this.data.renderMaterial,...L.drop(e,1).props}}),M(e.path,["shape"])&&this.updateParticleState({shape:{...this.data.shape,...L.drop(e,1).props}})}updateState(e,t){super.updateState(e,t),this.updateParticleState(e)}updateParticleState(e){if(this.emitter){if(e.colliderEntityId!==void 0&&e.colliderEntityId!==null){let t=this.context.scene.findFrom(e.colliderEntityId,this);this.colliderEntities=t?[t]:[]}e.colliderEntityId===null&&(this.colliderEntities=[]),this.emitter.updateState(e),e.emitTimeCycle&&this.started&&this.start()}}updateFromColliderEntity(e){!this.emitter||(this.emitter.updateForceFieldParameters(e),this.stop(),this.start())}start(e=0){var t;this.currentLoopTime=0,clearTimeout(this.timeoutId),e?this.timeoutId=window.setTimeout(()=>{this.start(0)},e):(this.started=!0,this.stopped=!1,this.isFrozen=!1,(t=this.emitter)==null||t.startEmitting(this.actualTime/1e3),this._requestRender())}froze(){this.isFrozen=!0,this._requestRender()}unFroze(){this.isFrozen=!1,this._requestRender()}stop(){var e;this.stopped=!0,this.currentLoopTime=0,(e=this.emitter)==null||e.stopEmitting(),clearTimeout(this.timeoutId),this._requestRender()}reset(){var e;this.started=!1,this.stopped=!1,(e=this.emitter)==null||e.reset(),this._requestRender()}_requestRender(){this.context.shared.requestRender()}wakeUp(){this.isIdle=!1}sleep(){this.isIdle=!0,this.reset()}},ge=class{constructor(e,t,i,s,n){this.data=e,this.page=t,this.shared=i,this.condition=s,this.delay=0,this.emission=e.emission,e.delay!==void 0&&(this.delay=e.delay),this.particleSystem=this.page.scene.findFrom(this.data.emitterObjectId,n)}toggleEmitting(){this.particleSystem.started&&!this.particleSystem.stopped?this.stop(this.delay):this.start(this.delay)}toggleFroze(){this.particleSystem.started&&!this.particleSystem.isFrozen?this.freeze(this.delay):this.unFreeze(this.delay)}start(e=0){e?this.delayTimerId=window.setTimeout(()=>{this.start(0),this.clearDelay()},e):this.particleSystem.start()}stop(e=0){e?this.delayTimerId=window.setTimeout(()=>{this.stop(0),this.clearDelay()},e):this.particleSystem.stop()}freeze(e=0){e?this.delayTimerId=window.setTimeout(()=>{this.freeze(0),this.clearDelay()},e):this.particleSystem.froze()}unFreeze(e=0){e?this.delayTimerId=window.setTimeout(()=>{this.unFreeze(0),this.clearDelay()},e):this.particleSystem.unFroze()}reset(e=0){e?this.delayTimerId=window.setTimeout(()=>{this.reset(0),this.clearDelay()},e):this.particleSystem.reset()}reverseFromCurrent(){switch(this.emission){case"emitToggle":this.toggleEmitting();break;case"pauseToggle":this.toggleFroze()}}dispatchBasic(){if(A(this.shared,this.condition)===!1||!this.particleSystem)return!1;switch(this.emission){case"start":this.start(this.delay);break;case"emitToggle":this.toggleEmitting();break;case"pause":this.freeze(this.delay);break;case"pauseToggle":this.toggleFroze();break;case"stop":this.stop(this.delay);break;case"reset":this.reset(this.delay)}}dispatchConditional(){if(A(this.shared,this.condition)===!1||!this.particleSystem)return!1;switch(this.emission){case"start":this.start(this.delay);break;case"stop":this.stop(this.delay);break;case"reset":this.reset(this.delay)}}dispatchGameControl(e){if(A(this.shared,this.condition)===!1||!this.particleSystem)return!1;e==="start"?this.start(this.delay):this.stop(this.delay)}dispose(){!this.particleSystem||(this.particleSystem.reset(),this.clearDelay())}clearDelay(){this.delayTimerId&&(clearTimeout(this.delayTimerId),delete this.delayTimerId)}};$("Particle",(e,t,i)=>new Se(e,t,i)),Y("Particles",({data:e,page:t,shared:i,actionCondition:s,object:n})=>new ge(e,t,i,s,n)),K("particles");
