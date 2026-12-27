// 3D massing of the architecture in the building frame: storeys extruded from the footprint, cores,
// columns at the bay corners, the plot and the neighbours. Rebuilt as the intent changes.
import { useEffect, useRef } from 'react'
import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import type { Intent } from '../api/types'
import { baysInFootprint, buildable, enuToFrame, nodesOf, type Pt } from '../geo'

const shape = (r: Pt[]) => {
  const s = new THREE.Shape()
  r.forEach(([x, y], i) => (i ? s.lineTo(x, y) : s.moveTo(x, y)))
  s.closePath()
  return s
}

export default function Massing3D({ intent: P }: { intent: Intent }) {
  const host = useRef<HTMLDivElement>(null)
  const cam = useRef<{ pos: THREE.Vector3; target: THREE.Vector3 } | null>(null)

  useEffect(() => {
    const el = host.current!
    const renderer = new THREE.WebGLRenderer({ antialias: true })
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
    renderer.setClearColor(0xffffff)
    el.appendChild(renderer.domElement)
    const scene = new THREE.Scene()
    const camera = new THREE.PerspectiveCamera(35, 1, 0.1, 3000)
    camera.up.set(0, 0, 1)
    const controls = new OrbitControls(camera, renderer.domElement)
    scene.add(new THREE.HemisphereLight(0xffffff, 0xb9b6ad, 2.4))
    const sun = new THREE.DirectionalLight(0xffffff, 1.5)
    sun.position.set(-40, -60, 90)
    scene.add(sun)

    const A = P.architecture
    const fp = A.footprint
    const edgeMat = new THREE.LineBasicMaterial({ color: 0x1f1f1f })
    const add = (geo: THREE.BufferGeometry, mat: THREE.Material, z = 0, edges = true) => {
      const m = new THREE.Mesh(geo, mat)
      m.position.z = z
      scene.add(m)
      if (edges) {
        const e = new THREE.LineSegments(new THREE.EdgesGeometry(geo, 20), edgeMat)
        e.position.z = z
        scene.add(e)
      }
      return m
    }

    // plot, buildable area and neighbours
    const S = P.site
    if (S.boundary && S.boundary.length > 2) {
      const plot = enuToFrame(S.boundary, A.frame)
      add(new THREE.ShapeGeometry(shape(plot)), new THREE.MeshBasicMaterial({ color: 0xeeeeee, side: THREE.DoubleSide }), -0.02, true)
      const bl = enuToFrame(buildable(S.boundary, S.setbacks), A.frame)
      if (bl.length > 2) {
        const pts = [...bl, bl[0]].map(([x, y]) => new THREE.Vector3(x, y, 0.01))
        const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineDashedMaterial({ color: 0x1a56db, dashSize: 0.8, gapSize: 0.5 }))
        line.computeLineDistances()
        scene.add(line)
      }
    }
    for (const c of S.context ?? []) {
      const r = enuToFrame(c.footprint, A.frame)
      add(new THREE.ExtrudeGeometry(shape(r), { depth: c.height ?? 9, bevelEnabled: false }),
        new THREE.MeshLambertMaterial({ color: 0xdedede, transparent: true, opacity: 0.7 }), 0, true)
    }

    // storeys
    let z = 0
    const slab = P.structure.slab_thickness ?? 0.22
    const floorMat = new THREE.MeshLambertMaterial({ color: 0xf4f4f4 })
    const glassMat = new THREE.MeshLambertMaterial({ color: 0xbfd3f2, transparent: true, opacity: 0.28, depthWrite: false })
    for (const s of A.storeys) {
      add(new THREE.ExtrudeGeometry(shape(fp), { depth: Math.max(0.05, s.height - slab), bevelEnabled: false }), glassMat, z, true)
      z += s.height
      add(new THREE.ExtrudeGeometry(shape(fp), { depth: slab, bevelEnabled: false }), floorMat, z - slab, true)
    }
    const H = z

    // cores full height, columns at the bay corners
    const coreMat = new THREE.MeshLambertMaterial({ color: 0x9a9a9a })
    for (const c of A.cores) {
      const g = new THREE.BoxGeometry(c.w, c.d, H + 1.2)
      const m = add(g, coreMat, 0, true)
      m.position.set(c.x + c.w / 2, c.y + c.d / 2, (H + 1.2) / 2)
      scene.children[scene.children.length - 1].position.copy(m.position)
    }
    const bays = baysInFootprint(A.grid.x, A.grid.y, fp)
    const col = P.structure.columns.find((c) => c.storeys[0] === 1) ?? P.structure.columns[0]
    const colMat = new THREE.MeshLambertMaterial({ color: 0x5a5a5a })
    const colGeo = new THREE.BoxGeometry(col.b, col.h, H)
    for (const k of nodesOf(bays)) {
      const [ix, iy] = k.split(',').map(Number)
      const m = new THREE.Mesh(colGeo, colMat)
      m.position.set(A.grid.x[ix], A.grid.y[iy], H / 2)
      scene.add(m)
    }

    // camera: keep the user's view across rebuilds, fit the first time
    const xs = fp.map((p) => p[0]), ys = fp.map((p) => p[1])
    const cx = (Math.min(...xs) + Math.max(...xs)) / 2, cy = (Math.min(...ys) + Math.max(...ys)) / 2
    const radius = 0.5 * Math.hypot(Math.max(...xs) - Math.min(...xs) + 8, Math.max(...ys) - Math.min(...ys) + 8, H)
    const target = new THREE.Vector3(cx, cy, H / 2)
    const dir = new THREE.Vector3(1.3, -1.6, 1.0).normalize()
    if (cam.current) {
      camera.position.copy(cam.current.pos)
      controls.target.copy(cam.current.target)
    }
    const render = () => renderer.render(scene, camera)
    controls.addEventListener('change', () => {
      cam.current = { pos: camera.position.clone(), target: controls.target.clone() }
      render()
    })
    const resize = () => {
      const w = el.clientWidth, h = el.clientHeight
      renderer.setSize(w, h, false)
      renderer.domElement.style.width = w + 'px'
      renderer.domElement.style.height = h + 'px'
      camera.aspect = w / Math.max(h, 1)
      camera.updateProjectionMatrix()
      if (!cam.current) {
        const vf = THREE.MathUtils.degToRad(camera.fov) / 2
        const hz = Math.atan(Math.tan(vf) * camera.aspect)
        camera.position.copy(target).addScaledVector(dir, (radius / Math.sin(Math.min(vf, hz))) * 1.1)
        controls.target.copy(target)
      }
      controls.update()
      render()
    }
    const ro = new ResizeObserver(resize)
    ro.observe(el)
    resize()
    return () => {
      ro.disconnect()
      controls.dispose()
      renderer.dispose()
      scene.traverse((o) => {
        const m = o as THREE.Mesh
        m.geometry?.dispose?.()
        const mat = m.material as THREE.Material | THREE.Material[] | undefined
        if (Array.isArray(mat)) mat.forEach((x) => x.dispose())
        else mat?.dispose?.()
      })
      el.removeChild(renderer.domElement)
    }
  }, [P])

  return <div ref={host} className="massing" />
}
