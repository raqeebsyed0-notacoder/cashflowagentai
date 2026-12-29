import{r as R}from"./chunk-runtime-chunk-2CXAWNSG.js";import{c as x,fd as S,bD as W,fe as z,T as M,e as f,$ as d,bv as I,a as D,bH as w,n as E,W as T,a1 as _,a5 as O,o as V,X as U,f7 as F,cb as j,bg as q,U as Q,r as v,bk as B,h as Y,C as b,dj as N,cl as L,i as k}from"./chunk-runtime-updater-7YDUOTW5.js";import"./app.js";var p=class{};x(p,"DepthMapRange",65536),x(p,"MemoryPageSize",65536),x(p,"BytesPerFloat",4),x(p,"BytesPerInt",4);var P,C=function(){let e=new Float32Array(1),t=new Int32Array(e.buffer);return function(n){return e[0]=n,t[0]}}(),G=function(e,t,n,s){return e+(t<<8)+(n<<16)+(s<<24)},A=new d,y=class extends D{constructor(e,t,n,s,a=!1,r=1,o,l){super(n,s),this.splatCount=t,this.meshIndexIntervals=o,this.meshMatrixWorlds=l,this.splatBuffers=e,this.geometry=n,this.material=s,this.splatDataTextures=null,this.halfPrecisionCovariancesOnGPU=a,this.devicePixelRatio=r,this.resetLocalSplatDataAndTexturesFromSplatBuffer()}static buildMesh(e,t,n=!1,s=1,a,r){let o=y.buildGeomtery(t),l=y.buildMaterial(a);return new y(e,t,o,l,n,s,a,r)}static buildMaterial(e){if(w()==="webgpu"){let n=R();if(n)return n.createSplatMaterial(e)}let t={covariancesTexture:{type:"t",value:null},centersColorsTexture:{type:"t",value:null},meshIndexIntervals:{value:e},meshMatrixWorldsTexture:{type:"t",value:null},focal:{type:"v2",value:new d},viewport:{type:"v2",value:new d},basisViewport:{type:"v2",value:new d},debugColor:{type:"v3",value:new E},covariancesTextureSize:{type:"v2",value:new d(1024,1024)},centersColorsTextureSize:{type:"v2",value:new d(1024,1024)},orthoZoom:{type:"f",value:-1}};return new T({uniforms:t,vertexShader:`
            precision highp float;
            #include <common>

            attribute uint splatIndex;

            uniform highp sampler2D covariancesTexture;
            uniform highp usampler2D centersColorsTexture;
            uniform vec2 focal;
            uniform vec2 viewport;
            uniform vec2 basisViewport;
            uniform vec2 covariancesTextureSize;
            uniform vec2 centersColorsTextureSize;
						uniform highp sampler2D meshMatrixWorldsTexture;
						uniform uint meshIndexIntervals[257];
						uniform float orthoZoom;

            varying vec4 vColor;
            varying vec2 vUv;

            varying vec2 vPosition;

            const vec4 encodeNorm4 = vec4(1.0 / 255.0, 1.0 / 255.0, 1.0 / 255.0, 1.0 / 255.0);
            const uvec4 mask4 = uvec4(uint(0x000000FF), uint(0x0000FF00), uint(0x00FF0000), uint(0xFF000000));
            const uvec4 shift4 = uvec4(0, 8, 16, 24);
            vec4 uintToRGBAVec (uint u) {
               uvec4 urgba = mask4 & u;
               urgba = urgba >> shift4;
               vec4 rgba = vec4(urgba) * encodeNorm4;
               return rgba;
            }

            vec2 getDataUV(in int stride, in int offset, in vec2 dimensions) {
                vec2 samplerUV = vec2(0.0, 0.0);
                float d = float(splatIndex * uint(stride) + uint(offset)) / dimensions.x;
                samplerUV.y = float(floor(d)) / dimensions.y;
                samplerUV.x = fract(d);
                return samplerUV;
            }

            void main () {
                uvec4 sampledCenterColor = texture(centersColorsTexture, getDataUV(1, 0, centersColorsTextureSize));
                vec3 splatCenter = uintBitsToFloat(uvec3(sampledCenterColor.gba));
                vColor = uintToRGBAVec(sampledCenterColor.r);

                vPosition = position.xy * 2.0;

								uint meshIndex;
								for (int i = 1; i < 257; i++) {
									if (splatIndex < meshIndexIntervals[i]) {
										meshIndex = uint(i - 1);
										break;
									}
								}

								float strideMulmeshIndex = float(4u*meshIndex);
								float meshMatrixWorldsTextureLength = float(256*4);

								mat4 modelMat = mat4(
									texture(meshMatrixWorldsTexture, vec2((strideMulmeshIndex+0.0)/meshMatrixWorldsTextureLength, 0)),
									texture(meshMatrixWorldsTexture, vec2((strideMulmeshIndex+1.0)/meshMatrixWorldsTextureLength, 0)),
									texture(meshMatrixWorldsTexture, vec2((strideMulmeshIndex+2.0)/meshMatrixWorldsTextureLength, 0)),
									texture(meshMatrixWorldsTexture, vec2((strideMulmeshIndex+3.0)/meshMatrixWorldsTextureLength, 0))
								);
								mat4 modelViewMat = viewMatrix * modelMat;
								vec4 viewCenter = modelViewMat * vec4(splatCenter, 1.0); 
                vec4 clipCenter = projectionMatrix * viewCenter;

                vec2 sampledCovarianceA = texture(covariancesTexture, getDataUV(3, 0, covariancesTextureSize)).rg;
                vec2 sampledCovarianceB = texture(covariancesTexture, getDataUV(3, 1, covariancesTextureSize)).rg;
                vec2 sampledCovarianceC = texture(covariancesTexture, getDataUV(3, 2, covariancesTextureSize)).rg;

                vec3 cov3D_M11_M12_M13 = vec3(sampledCovarianceA.rg, sampledCovarianceB.r);
                vec3 cov3D_M22_M23_M33 = vec3(sampledCovarianceB.g, sampledCovarianceC.rg);

                
                mat3 Vrk = mat3(
                    cov3D_M11_M12_M13.x, cov3D_M11_M12_M13.y, cov3D_M11_M12_M13.z,
                    cov3D_M11_M12_M13.y, cov3D_M22_M23_M33.x, cov3D_M22_M23_M33.y,
                    cov3D_M11_M12_M13.z, cov3D_M22_M23_M33.y, cov3D_M22_M23_M33.z
                );
                float s = 1.0 / (viewCenter.z * viewCenter.z);

                mat3 W = transpose(mat3(modelViewMat));
                mat3 T = orthoZoom > 0.0 ? W : W * mat3(
									focal.x / viewCenter.z, 0., -(focal.x * viewCenter.x) * s,
									0., focal.y / viewCenter.z, -(focal.y * viewCenter.y) * s,
									0., 0., 0.
								);
                mat3 cov2Dm = transpose(T) * Vrk * T;
                cov2Dm[0][0] += 0.3;
                cov2Dm[1][1] += 0.3;

                
                
                
                
                vec3 cov2Dv = vec3(cov2Dm[0][0], cov2Dm[0][1], cov2Dm[1][1]);

                vec3 ndcCenter = clipCenter.xyz / clipCenter.w;

                
                
                
                
                
                
                
                
                float a = cov2Dv.x;
                float d = cov2Dv.z;
                float b = cov2Dv.y;
                float D = a * d - b * b;
                float trace = a + d;
                float traceOver2 = 0.5 * trace;
                float term2 = sqrt(trace * trace / 4.0 - D);
                float eigenValue1 = traceOver2 + term2;
								float eigenValue2 = max(traceOver2 - term2, 0.00); 

                const float maxSplatSize = 1024.0;
                vec2 eigenVector1 = normalize(vec2(b, eigenValue1 - a));
                
                vec2 eigenVector2 = vec2(eigenVector1.y, -eigenVector1.x);
                vec2 basisVector1 = eigenVector1 * min(sqrt(2.0 * eigenValue1), maxSplatSize);
                vec2 basisVector2 = eigenVector2 * min(sqrt(2.0 * eigenValue2), maxSplatSize);

                vec2 ndcOffset = vec2(vPosition.x * basisVector1 + vPosition.y * basisVector2) * basisViewport;

								if (orthoZoom > 0.0) {
									ndcOffset *= orthoZoom;
								}

                gl_Position = vec4(ndcCenter.xy + ndcOffset, ndcCenter.z, 1.0);
            }`,fragmentShader:`
            precision highp float;
            #include <common>

            uniform vec3 debugColor;

            varying vec4 vColor;
            varying vec2 vUv;

            varying vec2 vPosition;
						layout(location = 1) out vec4 gVelocity; 

            void main () {
                
                
                float A = -dot(vPosition, vPosition);
                if (A < -4.0) discard;
                vec3 color = vColor.rgb;
                A = exp(A) * vColor.a;
                gl_FragColor = vec4(color.rgb, A);
								gVelocity = vec4(0.0); 
            }`,transparent:!0,alphaTest:1,blending:O,depthTest:!0,depthWrite:!1,side:_})}static buildGeomtery(e){let t=new V;t.setIndex([0,1,2,0,2,3]);let n=new Float32Array(12),s=new U(n,3);t.setAttribute("position",s),s.setXYZ(0,-1,-1,0),s.setXYZ(1,-1,1,0),s.setXYZ(2,1,1,0),s.setXYZ(3,1,-1,0),s.needsUpdate=!0;let a=new F().copy(t),r=new Uint32Array(e),o=new j(r,1,!1);return o.setUsage(q),a.setAttribute("splatIndex",o),a.instanceCount=e,a}resetLocalSplatDataAndTexturesFromSplatBuffer(){this.updateLocalSplatDataFromSplatBuffer(),this.allocateAndStoreLocalSplatDataInTextures()}updateLocalSplatDataFromSplatBuffer(){this.splatBuffers.forEach(s=>s.buildPreComputedBuffers()),this.covariances=new Float32Array(6*this.splatCount),this.colors=new Uint8Array(4*this.splatCount),this.centers=new Float32Array(3*this.splatCount);let e=0,t=0,n=0;for(let s of this.splatBuffers){let a=s.nsplats;this.colors.subarray(e,e+4*a).set(s.colorsA),e+=4*a,this.centers.subarray(t,t+3*a).set(s.decoded.xyz.denormDequant().data),t+=3*a,this.covariances.subarray(n,n+6*a).set(new Float32Array(s.precomputedCovarianceBufferData)),n+=6*a}}allocateAndStoreLocalSplatDataInTextures(){let e=this.splatCount,t=new d(4096,1024);for(;t.x*t.y*2<6*e;)t.y*=2;let n,s,a=new d(4096,1024);for(;a.x*a.y*4<4*e;)a.y*=2;if(this.halfPrecisionCovariancesOnGPU){s=new Uint16Array(t.x*t.y*2);for(let i=0;i<this.covariances.length;i++)s[i]=Q.toHalfFloat(this.covariances[i]);n=new v(s,t.x,t.y,B,Y)}else s=new Float32Array(t.x*t.y*2),s.set(this.covariances),n=new v(s,t.x,t.y,B,b);n.needsUpdate=!0,this.material.uniforms.covariancesTexture.value=n,this.material.uniforms.covariancesTextureSize.value.copy(t);let r=new Uint32Array(a.x*a.y*4);for(let i=0;i<e;i++){let u=4*i,m=3*i,h=4*i;r[h]=G(this.colors[u],this.colors[u+1],this.colors[u+2],this.colors[u+3]),r[h+1]=C(this.centers[m]),r[h+2]=C(this.centers[m+1]),r[h+3]=C(this.centers[m+2])}let o=new v(r,a.x,a.y,N,L);w()!=="webgpu"&&(o.internalFormat="RGBA32UI"),o.needsUpdate=!0,this.material.uniforms.centersColorsTexture.value=o,this.material.uniforms.centersColorsTextureSize.value.copy(a);let l=new Float32Array(4096);for(let i=0;i<this.meshMatrixWorlds.length;i++)l.set(this.meshMatrixWorlds[i].elements,16*i);let c=new v(l,1024,1,k,b);c.needsUpdate=!0,this.material.uniforms.meshMatrixWorldsTexture.value=c,this.material.uniformsNeedUpdate=!0,this.splatDataTextures={covariances:{data:s,texture:n,size:t},centerColors:{data:r,texture:o,size:a},meshMatrixWorlds:{data:l,texture:c}}}updateIndexes(e){let t=this.geometry;t.attributes.splatIndex.set(e),t.attributes.splatIndex.needsUpdate=!0,t.instanceCount=e.length}updateUniforms(e,t,n,s){this.splatCount>0&&(A.set(e.x*this.devicePixelRatio,e.y*this.devicePixelRatio),this.material.uniforms.viewport.value.copy(A),this.material.uniforms.basisViewport.value.set(2/A.x,2/A.y),this.material.uniforms.focal.value.set(t,n),this.material.uniforms.orthoZoom.value=s,this.material.uniformsNeedUpdate=!0)}getSplatDataTextures(){return this.splatDataTextures}getSplatCount(){return this.splatCount}getCenters(){return this.centers}getColors(){return this.colors}getCovariances(){return this.covariances}dispose(){this.geometry.dispose(),this.material.dispose(),this.splatDataTextures&&(this.splatDataTextures.covariances.texture.dispose(),this.splatDataTextures.centerColors.texture.dispose(),this.splatDataTextures.meshMatrixWorlds.texture.dispose()),this.removeFromParent()}};S.then(e=>P=e);var X=class{constructor(e={}){x(this,"updateView",function(){let t=new M,n=[],s=new f(0,0,-1),a=new f(0,0,-1),r=new f,o=new f;return function(l=!1,c){let i=this.updateMatrixWorldsInWorkerIfNeeded(),u=this.cropsChanged();if(!l){a.set(0,0,-1).applyQuaternion(c.quaternion);let h=!1,g=!1;if(a.dot(s)<=.95&&(h=!0),o.copy(c.position).sub(r).length()>=1&&(g=!0),!(h||g||i||u||this.needsInitialRender))return}this.needsInitialRender=!1,r.copy(c.position),s.copy(a),t.copy(c.matrixWorld).invert(),t.premultiply(this.dummyPerspectiveMatrix),n[0]=c.position.x,n[1]=c.position.y,n[2]=c.position.z;let m={sort:{view:t.elements,cameraPosition:n,splatRenderCount:this.splatRenderCount,splatSortCount:this.splatRenderCount},...i?{newMatrixWorlds:this.meshMatrixWorlds}:{},...u?{newCropsArray:this.cropsArray}:{}};this.sortRunning?this.queuedMessage=m:(this.queuedMessage=null,this.sortRunning=!0,this.sortWorker.postMessage(m))}}()),this.scene=e.scene,this.currentPage=null,this.devicePixelRatio=window.devicePixelRatio,this.sortWorker=null,this.splatRenderCount=0,this.splatSortCount=0,this.splatMesh=null,this.sortRunning=!1,this.meshMatrixWorlds=null,this.meshMatrixWorldsOld=null,this.cropsArray=null,this.splatEntries=null,this.queuedMessage=null,this.needsInitialRender=!0,this.dummyPerspectiveMatrix=new M().makePerspective(-1,1,-1,1,.1,1e3)}updateSplatMeshUniforms(e,t){let n=new d;this.splatMesh!==null&&this.splatMesh.getSplatCount()>0&&(e.getSize(n),this.cameraFocalLengthX=t.projectionMatrix.elements[0]*this.devicePixelRatio*n.x*.45,this.cameraFocalLengthY=t.projectionMatrix.elements[5]*this.devicePixelRatio*n.y*.45,this.splatMesh.updateUniforms(n,this.cameraFocalLengthX,this.cameraFocalLengthY,t.isPerspectiveCamera?-1:t.zoom*this.devicePixelRatio))}loadSplat(e={}){this.activePage=this.scene.activePage,e.position&&(e.position=new f().fromArray(e.position)),e.orientation&&(e.orientation=new I().fromArray(e.orientation)),e.halfPrecisionCovariances=!!e.halfPrecisionCovariances;let t=[];if(this.splatEntries=t,this.activePage.traverseVisibleEntity(r=>{r.data.type==="Splat"&&t.push(r)}),this.splatMesh&&this.splatMesh.dispose(),t.length===0)return this.splatMesh=null,!1;this.meshMatrixWorlds=t.map(r=>r.matrixWorld),this.meshMatrixWorldsOld=t.map(r=>r.matrixWorld.clone()),this.cropsArray=t.map(r=>r.data.crops.map(o=>o.data)),this._splatBufferCache??(this._splatBufferCache=new WeakMap);let n=t.map(r=>{let o=this._splatBufferCache.get(r.data.buffer);return o===void 0&&(o=new P.GSplineBuffer(new Uint8Array(r.data.buffer).buffer),this._splatBufferCache.set(r.data.buffer,o)),o}),s=0,a=[0];for(let r of n)s+=r.getSplatCount(),a.push(s);return this.setupSplatMesh(n,s,e.position,e.orientation,e.halfPrecisionCovariances,this.devicePixelRatio,a,this.meshMatrixWorlds),this.setupSortWorker(s),!0}updateMatrixWorldsInWorkerIfNeeded(){let e=this.splatDataTextures.meshMatrixWorlds.data;for(let t=0;t<this.meshMatrixWorlds.length;t++)e.set(this.meshMatrixWorlds[t].elements,16*t);return this.splatDataTextures.meshMatrixWorlds.texture.needsUpdate=!0,!this.meshMatrixWorlds.every((t,n)=>t.equals(this.meshMatrixWorldsOld[n]))&&(this.meshMatrixWorldsOld=this.meshMatrixWorlds.map(t=>t.clone()),!0)}cropsChanged(){let e=!1;return this.splatEntries.forEach((t,n)=>{var s;t.data.crops.forEach((a,r)=>{this.cropsArray[n][r]===void 0?(e=!0,this.cropsArray[n][r]=a.data):Object.entries(a.data).forEach(([o,l])=>{var c;(Array.isArray(l)&&l.some((i,u)=>i!==this.cropsArray[n][r][o][u])||l!==((c=this.cropsArray[n][r])==null?void 0:c[o]))&&(e=!0,this.cropsArray[n][r][o]=l)})}),t.data.crops.length!==((s=this.cropsArray[n])==null?void 0:s.length)&&(this.cropsArray[n].length=t.data.crops.length,e=!0)}),e}setupSplatMesh(e,t,n=new f,s=new I,a=!1,r=1,o,l){this.splatMesh=y.buildMesh(e,t,a,r,o,l),this.splatMesh.position.copy(n),this.splatMesh.quaternion.copy(s),this.splatMesh.frustumCulled=!1,this.splatMesh.renderOrder=99999,this.splatRenderCount=t,this.splatMesh.onBeforeRender=(c,i,u)=>this.update(c,u),this.splatMesh.runBeforeRenderWhenBundled=!0}setupSortWorker(e){this.sortWorker=function(t){let n=new Worker(URL.createObjectURL(new Blob(["(",`
function sortWorker(self) {
	let wasmInstance;
	let splatCount;
	let splatRC;
	let indexesOffset;
	let positionsOffset;
	let viewProjOffset;
	let frequenciesOffset;
	let indexesOutOffset;
	let sortBuffersOffset;
	let wasmMemory;
	let positions;

	let Constants;
	let floatPositions;
	let meshIndexIntervals;
	let meshMatrixWorlds;
	let cropsArray;

	function sort(viewProj) {
		// console.time('WASM SORT');
		const viewProjArray = new Float64Array(wasmMemory, viewProjOffset, 16);
		for (let i = 0; i < 16; i++) {
			viewProjArray[i] = viewProj[i];
		}
		let indexesBuffer;
		// console.timeEnd('WASM SORT');
		if (splatRC > 1) {
			wasmInstance.exports.sortIndexes(
				indexesOffset,
				positionsOffset,
				sortBuffersOffset,
				viewProjOffset,
				frequenciesOffset,
				indexesOutOffset,
				Constants.DepthMapRange,
				splatRC
			);
			const indexes = new Uint32Array(splatRC);
			indexesBuffer = indexes.buffer;
			indexes.set(new Uint32Array(wasmMemory, indexesOutOffset, splatRC));
		} else if (splatRC === 1) {
			const indexes = new Uint32Array(splatRC);
			indexes[0] = new Uint32Array(wasmMemory, indexesOffset, splatCount)[0];
			indexesBuffer = indexes.buffer;
		} else {
			indexesBuffer = new ArrayBuffer(0);
		}

		self.postMessage(
			{
				sortDone: true,
				indexesBuffer,
			},
			[indexesBuffer]
		);
	}
	function updateRenderedSplats(
		meshMatrixWorlds,
		cropsArray,
		meshIndexIntervals
	) {
		const renderedPositions = new Float32Array(
			wasmMemory,
			positionsOffset,
			splatCount * 3
		);
		splatRC = 0;
		const wasmMemoryIndexes = new Uint32Array(
			wasmMemory,
			indexesOffset,
			splatCount
		);
		for (let i = 0; i < meshIndexIntervals.length - 1; i++) {
			const crops = cropsArray[i];
			const matrixWorld = meshMatrixWorlds[i].elements;
			const paramsIn = crops
				.filter((a) => a.enabled && a.mode === 'Include')
				.map((c) =>
					c.type === 'Box'
						? computeBoundingBoxVertices(c)
						: computeEllipsoidParams(c)
				);
			const paramsOut = crops
				.filter((a) => a.enabled && a.mode === 'Exclude')
				.map((c) =>
					c.type === 'Box'
						? computeBoundingBoxVertices(c)
						: computeEllipsoidParams(c)
				);
			for (let j = meshIndexIntervals[i]; j < meshIndexIntervals[i + 1]; j++) {
				const x = floatPositions[j * 3];
				const y = floatPositions[j * 3 + 1];
				const z = floatPositions[j * 3 + 2];
				if (
					(paramsIn.length === 0 || isInBounds(x, y, z, paramsIn)) &&
					(paramsOut.length === 0 || !isInBounds(x, y, z, paramsOut))
				) {
					const w =
						1 /
						(matrixWorld[3] * x +
							matrixWorld[7] * y +
							matrixWorld[11] * z +
							matrixWorld[15]);
					renderedPositions[splatRC * 3] =
						(matrixWorld[0] * x +
							matrixWorld[4] * y +
							matrixWorld[8] * z +
							matrixWorld[12]) *
						w;
					renderedPositions[splatRC * 3 + 1] =
						(matrixWorld[1] * x +
							matrixWorld[5] * y +
							matrixWorld[9] * z +
							matrixWorld[13]) *
						w;
					renderedPositions[splatRC * 3 + 2] =
						(matrixWorld[2] * x +
							matrixWorld[6] * y +
							matrixWorld[10] * z +
							matrixWorld[14]) *
						w;
					wasmMemoryIndexes[splatRC] = j;
					splatRC++;
				}
			}
		}
	}
	function getOutOfBoundsIndexes(floatPositions, crops) {
		const outOfBoundsIndexes = [];
		const paramsIn = crops
			.filter((a) => a.enabled && a.mode === 'Include')
			.map((c) =>
				c.type === 'Box'
					? computeBoundingBoxVertices(c)
					: computeEllipsoidParams(c)
			);
		const paramsOut = crops
			.filter((a) => a.enabled && a.mode === 'Exclude')
			.map((c) =>
				c.type === 'Box'
					? computeBoundingBoxVertices(c)
					: computeEllipsoidParams(c)
			);

		const len = floatPositions.length;
		for (let j = 0; j < len; j += 3) {
			const x = floatPositions[j];
			const y = floatPositions[j + 1];
			const z = floatPositions[j + 2];
			if (
				(paramsIn.length === 0 || isInBounds(x, y, z, paramsIn)) &&
				(paramsOut.length === 0 || !isInBounds(x, y, z, paramsOut))
			) {
				// in bounds: intentionally skip
			} else {
				outOfBoundsIndexes.push(j / 3);
			}
		}
		// console.log(outOfBoundsIndexes);
		return outOfBoundsIndexes;
	}

	function isInBounds(x, y, z, params, mode) {
		return params[mode === 'Intersect' ? 'every' : 'some']((param) => {
			const t = applyRotationMatrix(
				x,
				y,
				z,
				param.invRotationMatrix,
				param.cropCenter
			);
			return Array.isArray(param)
				? isVertexInsideBoundingBox(t.x, t.y, t.z, param)
				: isPointInsideEllipsoid(t.x, t.y, t.z, param);
		});
	}
	function applyRotationMatrix(_x, _y, _z, e, pivot) {
		const x = _x - pivot[0];
		const y = _y - pivot[1];
		const z = _z - pivot[2];
		const w = 1 / (e[3] * x + e[7] * y + e[11] * z + e[15]);
		return {
			x: (e[0] * x + e[4] * y + e[8] * z + e[12]) * w + pivot[0],
			y: (e[1] * x + e[5] * y + e[9] * z + e[13]) * w + pivot[1],
			z: (e[2] * x + e[6] * y + e[10] * z + e[14]) * w + pivot[2],
		};
	}
	function computeBoundingBoxVertices(box) {
		const halfSizeX = box.cropSize[0] / 2;
		const halfSizeY = box.cropSize[1] / 2;
		const halfSizeZ = box.cropSize[2] / 2;
		const bounds = [
			box.cropCenter[0] - halfSizeX,
			box.cropCenter[1] - halfSizeY,
			box.cropCenter[2] - halfSizeZ,
			box.cropCenter[0] + halfSizeX,
			box.cropCenter[1] + halfSizeY,
			box.cropCenter[2] + halfSizeZ,
		];
		const invRotationMatrix = getInvRotationMatrix(box.cropRotation);
		return Object.assign(bounds, {
			invRotationMatrix,
			cropCenter: box.cropCenter,
		});
	}
	function getInvRotationMatrix(_rotation) {
		const te = [];
		const x = (_rotation[0] * Math.PI) / 180,
			y = (_rotation[1] * Math.PI) / 180,
			z = (_rotation[2] * Math.PI) / 180;
		const a = Math.cos(x),
			b = Math.sin(x);
		const c = Math.cos(y),
			d = Math.sin(y);
		const e = Math.cos(z),
			f = Math.sin(z);
		const ae = a * e,
			af = a * f,
			be = b * e,
			bf = b * f;

		te[0] = c * e;
		te[1] = -c * f;
		te[2] = d;

		te[4] = af + be * d;
		te[5] = ae - bf * d;
		te[6] = -b * c;

		te[8] = bf - ae * d;
		te[9] = be + af * d;
		te[10] = a * c;

		te[12] = 0;
		te[13] = 0;
		te[14] = 0;

		te[3] = 0;
		te[7] = 0;
		te[11] = 0;
		te[15] = 1;

		return te;
	}
	function isVertexInsideBoundingBox(x, y, z, bounds) {
		return (
			x >= bounds[0] &&
			x <= bounds[3] &&
			y >= bounds[1] &&
			y <= bounds[4] &&
			z >= bounds[2] &&
			z <= bounds[5]
		);
	}
	function computeEllipsoidParams(ellipsoid) {
		// Precompute the scaling factors
		const invRadiusX = 2 / ellipsoid.cropSize[0];
		const invRadiusY = 2 / ellipsoid.cropSize[1];
		const invRadiusZ = 2 / ellipsoid.cropSize[2];
		const invRotationMatrix = getInvRotationMatrix(ellipsoid.cropRotation);
		return {
			invRadiusX,
			invRadiusY,
			invRadiusZ,
			cropCenter: ellipsoid.cropCenter,
			invRotationMatrix,
		};
	}
	function isPointInsideEllipsoid(x, y, z, ellipsoidParams) {
		const _x = (x - ellipsoidParams.cropCenter[0]) * ellipsoidParams.invRadiusX;
		const _y = (y - ellipsoidParams.cropCenter[1]) * ellipsoidParams.invRadiusY;
		const _z = (z - ellipsoidParams.cropCenter[2]) * ellipsoidParams.invRadiusZ;
		return _x * _x + _y * _y + _z * _z <= 1;
	}

	self.onmessage = (e) => {
		if (e.data.getCroppedIndexes) {
			const outOfBoundsIndexes = new Uint32Array(
				getOutOfBoundsIndexes(new Float32Array(e.data.positions), e.data.crops)
			).buffer;
			self.postMessage(
				{
					outOfBoundsIndexes,
				},
				[outOfBoundsIndexes]
			);
		} else if (e.data.positions) {
			positions = e.data.positions;
			floatPositions = new Float32Array(positions);
			meshMatrixWorlds = e.data.meshMatrixWorlds;
			cropsArray = e.data.cropsArray;
			meshIndexIntervals = e.data.meshIndexIntervals;
			updateRenderedSplats(meshMatrixWorlds, cropsArray, meshIndexIntervals);
			self.postMessage({
				sortSetupComplete: true,
			});
		} else if (e.data.sort || e.data.newMatrixWorlds || e.data.newCropsArray) {
			if (e.data.newMatrixWorlds || e.data.newCropsArray) {
				cropsArray = e.data.newCropsArray || cropsArray;
				meshMatrixWorlds = e.data.newMatrixWorlds || meshMatrixWorlds;
				updateRenderedSplats(meshMatrixWorlds, cropsArray, meshIndexIntervals);
			}
			sort(e.data.sort.view, e.data.sort.cameraPosition);
		} else if (e.data.init) {
			// Yep, this is super hacky and gross :(
			Constants = e.data.init.Constants;

			splatCount = e.data.init.splatCount;

			const INDEXES_BYTES_PER_ENTRY = Constants.BytesPerInt;
			const POSITIONS_BYTES_PER_ENTRY = Constants.BytesPerFloat * 3;

			const sorterWasmBytes = new Uint8Array(e.data.init.sorterWasmBytes);
			const memoryBytesPerVertex =
				INDEXES_BYTES_PER_ENTRY + POSITIONS_BYTES_PER_ENTRY;
			const memoryRequiredForVertices = splatCount * memoryBytesPerVertex;
			const memoryRequiredForSortBuffers =
				splatCount * Constants.BytesPerInt * 2 +
				Constants.DepthMapRange * Constants.BytesPerInt * 2;
			const extraMemory = Constants.MemoryPageSize * 32;
			const totalRequiredMemory =
				memoryRequiredForVertices + memoryRequiredForSortBuffers + extraMemory;
			const totalPagesRequired =
				Math.floor(totalRequiredMemory / Constants.MemoryPageSize) + 1;
			const sorterWasmImport = {
				module: {},
				env: {
					memory: new WebAssembly.Memory({
						initial: totalPagesRequired * 2,
						maximum: totalPagesRequired * 3,
						shared: true,
					}),
				},
			};
			WebAssembly.compile(sorterWasmBytes)
				.then((wasmModule) => {
					return WebAssembly.instantiate(wasmModule, sorterWasmImport);
				})
				.then((instance) => {
					wasmInstance = instance;
					indexesOffset = 0;
					positionsOffset = splatCount * INDEXES_BYTES_PER_ENTRY;
					viewProjOffset =
						positionsOffset + splatCount * POSITIONS_BYTES_PER_ENTRY;
					sortBuffersOffset = viewProjOffset + 16 * Constants.BytesPerFloat * 2;
					frequenciesOffset =
						sortBuffersOffset + splatCount * Constants.BytesPerInt;
					indexesOutOffset =
						frequenciesOffset + Constants.DepthMapRange * Constants.BytesPerInt;
					wasmMemory = sorterWasmImport.env.memory.buffer;
					self.postMessage({
						sortSetupPhase1Complete: true,
					});
				});
		}
	};
}
`,")(self)"],{type:"application/javascript"}))),s=atob("AGFzbQEAAAAADwhkeWxpbmsuMAEEAAAAAAETA2AAAGAIf39/f39/f38AYAABfwISAQNlbnYGbWVtb3J5AgMAgIAEAwQDAAECBzkDEV9fd2FzbV9jYWxsX2N0b3JzAAALc29ydEluZGV4ZXMAARNlbXNjcmlwdGVuX3Rsc19pbml0AAIK3gMDAwABC9IDAwF/BnwBfgJAIAdFDQAgAysDUCEMIAMrAzAhDSADKwMQIQ5BACEDRP///////+9/IQtEAAAAAAAAEAAhCgNAIAIgA0ECdGoCfyAOIAEgA0EMbGoiCCoCALuiIA0gCCoCBLuioCAMIAgqAgi7oqBEAAAAAAAAsECiIgmZRAAAAAAAAOBBYwRAIAmqDAELQYCAgIB4CzYCACAJIAsgCSALYxshCyAJIAogCSAKZBshCiADQQFqIgMgB0cNAAsgB0UNACAGuCAKIAuhoyEJQQAhAwNAAn8gCSACIANBAnRqIgEoAgC3IAuhoiIKmUQAAAAAAADgQWMEQCAKqgwBC0GAgICAeAshCCABIAg2AgAgBCAIQQJ0aiIBIAEoAgBBAWo2AgAgA0EBaiIDIAdHDQALCyAGQQJPBEAgBCgCACEIQQEhAwNAIAQgA0ECdGoiASABKAIAIAhqIgg2AgAgA0EBaiIDIAZHDQALCyAHQQFrIgGtIQ8DQCAEIAIgD6dBAnQiA2ooAgBBAnRqIgcgBygCAEEBayIHNgIAIAUgASAHa0ECdGogACADaigCADYCACAPUCEDIA9CAX0hDyADRQ0ACyAGBEAgBEEAIAZBAnT8CwALCwQAQQAL"),a=new Uint8Array(s.length);for(let r=0;r<s.length;r++)a[r]=s.charCodeAt(r);return n.postMessage({init:{sorterWasmBytes:a.buffer,splatCount:t,Constants:{BytesPerFloat:p.BytesPerFloat,BytesPerInt:p.BytesPerInt,DepthMapRange:p.DepthMapRange,MemoryPageSize:p.MemoryPageSize}}}),n}(e),this.sortWorker.onmessage=t=>{var n;t.data.sortDone?(this.sortRunning=!1,(n=this.splatMesh)==null||n.updateIndexes(new Uint32Array(t.data.indexesBuffer)),this.lastSortTime=t.data.sortTime,this.queuedMessage&&(this.sortWorker.postMessage(this.queuedMessage),this.queuedMessage=null)):t.data.sortCanceled?this.sortRunning=!1:t.data.sortSetupPhase1Complete?this.sortWorker.postMessage({positions:this.splatMesh.getCenters().buffer,meshMatrixWorlds:this.splatMesh.meshMatrixWorlds,meshIndexIntervals:this.splatMesh.meshIndexIntervals,cropsArray:this.cropsArray}):t.data.sortSetupComplete&&(this.splatDataTextures=this.splatMesh.getSplatDataTextures(),this.scene.activePage.add(this.splatMesh),this.needsInitialRender=!0)}}update(e,t){this.splatMesh!==null&&(this.updateSplatMeshUniforms(e,t),this.updateView(!1,t))}getSplatMesh(){return this.splatMesh}};z(e=>new X({scene:e})),W("gaussian-splats");
