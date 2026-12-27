import { useEffect, useMemo, useRef, useState } from 'react'
import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import type { Bundle, Result } from '../api/types'
import { elementStatus, RESULT_COLOR, UTIL_STOPS, utilColor } from '../util'

type ColorBy = 'util' | 'result'

interface Props {
  bundle: Bundle
  selected: string | null
  onSelect: (id: string | null) => void
}

interface Pickable {
  mesh: THREE.Mesh
  id: string
  util: number | null
  result: Result
  storey: number // 0 = foundations
  kind: 'column' | 'beam' | 'footing'
}

function label(text: string, size = 64) {
  const c = document.createElement('canvas')
  c.width = 128
  c.height = 128
  const g = c.getContext('2d')!
  g.fillStyle = '#ffffff'
  g.beginPath()
  g.arc(64, 64, 50, 0, Math.PI * 2)
  g.fill()
  g.lineWidth = 6
  g.strokeStyle = '#1b1d21'
  g.stroke()
  g.fillStyle = '#1b1d21'
  g.font = `500 ${size}px Segoe UI, Helvetica, Arial, sans-serif`
  g.textAlign = 'center'
  g.textBaseline = 'middle'
  g.fillText(text, 64, 68)
  const t = new THREE.CanvasTexture(c)
  t.colorSpace = THREE.SRGBColorSpace
  const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: t, depthTest: false }))
  s.renderOrder = 10
  return s
}

export default function Viewer3D({ bundle, selected, onSelect }: Props) {
  const host = useRef<HTMLDivElement>(null)
  const three = useRef<{
    renderer: THREE.WebGLRenderer
    scene: THREE.Scene
    camera: THREE.PerspectiveCamera
    controls: OrbitControls
    picks: Pickable[]
    slabs: THREE.Object3D[]
    footings: THREE.Object3D[]
    render: () => void
  } | null>(null)
  const [colorBy, setColorBy] = useState<ColorBy>('util')
  const [showSlabs, setShowSlabs] = useState(true)
  const [maxStorey, setMaxStorey] = useState<number>(99)
  const [hover, setHover] = useState<{ id: string; x: number; y: number; util: number | null } | null>(null)
  const nStoreys = bundle.model.levels.length - 1

  useEffect(() => setMaxStorey(99), [nStoreys])

  // Build the scene whenever the bundle changes.
  useEffect(() => {
    const el = host.current!
    const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true })
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
    renderer.setClearColor(0xffffff)
    el.appendChild(renderer.domElement)
    const scene = new THREE.Scene()
    const camera = new THREE.PerspectiveCamera(35, 1, 0.1, 2000)
    camera.up.set(0, 0, 1)
    const controls = new OrbitControls(camera, renderer.domElement)
    controls.enableDamping = false

    scene.add(new THREE.HemisphereLight(0xffffff, 0xb9b6ad, 2.2))
    const sun = new THREE.DirectionalLight(0xffffff, 1.6)
    sun.position.set(-30, -50, 80)
    scene.add(sun)

    const { grid, members, footings, slabs, levels } = bundle.model
    const x0 = Math.min(...grid.x), x1 = Math.max(...grid.x)
    const y0 = Math.min(...grid.y), y1 = Math.max(...grid.y)
    const H = levels[levels.length - 1].z
    const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2

    // ground and grid
    const pad = 4
    const ground = new THREE.Mesh(
      new THREE.PlaneGeometry(x1 - x0 + 2 * pad, y1 - y0 + 2 * pad),
      new THREE.MeshBasicMaterial({ color: 0xd8d8d8, transparent: true, opacity: 0.35, depthWrite: false, side: THREE.DoubleSide }),
    )
    ground.position.set(cx, cy, 0)
    scene.add(ground)
    const lineMat = new THREE.LineDashedMaterial({ color: 0x8a8f98, dashSize: 0.4, gapSize: 0.25 })
    const addLine = (a: THREE.Vector3, b: THREE.Vector3) => {
      const l = new THREE.Line(new THREE.BufferGeometry().setFromPoints([a, b]), lineMat)
      l.computeLineDistances()
      scene.add(l)
    }
    grid.x.forEach((x, i) => {
      addLine(new THREE.Vector3(x, y0 - pad + 1, 0.01), new THREE.Vector3(x, y1 + pad - 1, 0.01))
      const s = label(grid.names_x[i])
      s.position.set(x, y0 - pad + 0.3, 0.02)
      s.scale.set(1.1, 1.1, 1)
      scene.add(s)
    })
    grid.y.forEach((y, i) => {
      addLine(new THREE.Vector3(x0 - pad + 1, y, 0.01), new THREE.Vector3(x1 + pad - 1, y, 0.01))
      const s = label(grid.names_y[i])
      s.position.set(x0 - pad + 0.3, y, 0.02)
      s.scale.set(1.1, 1.1, 1)
      scene.add(s)
    })

    const status = elementStatus(bundle.checks)
    const st = (id: string) => status.get(id) ?? { util: null, result: 'pass' as Result }
    const picks: Pickable[] = []
    const edgeMat = new THREE.LineBasicMaterial({ color: 0x1b1d21, transparent: true, opacity: 0.18 })
    const addBox = (w: number, d: number, h: number, pos: THREE.Vector3, rotZ = 0) => {
      const geo = new THREE.BoxGeometry(w, d, h)
      const mesh = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ color: 0xc9ccd2, roughness: 0.85, metalness: 0 }))
      mesh.position.copy(pos)
      mesh.rotation.z = rotZ
      mesh.add(new THREE.LineSegments(new THREE.EdgesGeometry(geo), edgeMat))
      scene.add(mesh)
      return mesh
    }

    for (const m of members) {
      const [ax, ay, az] = m.p1
      const [bx, by, bz] = m.p2
      if (m.kind === 'column') {
        const mesh = addBox(m.b, m.h, bz - az, new THREE.Vector3(ax, ay, (az + bz) / 2))
        picks.push({ mesh, id: m.id, ...st(m.id), storey: m.storey, kind: 'column' })
      } else {
        const len = Math.hypot(bx - ax, by - ay)
        const ang = Math.atan2(by - ay, bx - ax)
        const mesh = addBox(len, m.b, m.h, new THREE.Vector3((ax + bx) / 2, (ay + by) / 2, az - m.h / 2), ang)
        picks.push({ mesh, id: m.id, ...st(m.id), storey: m.storey, kind: 'beam' })
      }
    }
    const footObjs: THREE.Object3D[] = []
    for (const f of footings) {
      const mesh = addBox(f.B, f.L, f.t, new THREE.Vector3(f.x, f.y, -f.D + f.t / 2))
      picks.push({ mesh, id: f.id, ...st(f.id), storey: 0, kind: 'footing' })
      // short stub from the footing to ground level
      footObjs.push(mesh)
    }
    const slabObjs: THREE.Object3D[] = []
    const slabMat = new THREE.MeshStandardMaterial({ color: 0xe9e6de, transparent: true, opacity: 0.42, depthWrite: false })
    for (const s of slabs) {
      const g = new THREE.BoxGeometry(s.x1 - s.x0, s.y1 - s.y0, s.t)
      const mesh = new THREE.Mesh(g, slabMat)
      mesh.position.set((s.x0 + s.x1) / 2, (s.y0 + s.y1) / 2, s.z - s.t / 2)
      mesh.userData.level = s.level
      scene.add(mesh)
      slabObjs.push(mesh)
    }

    // Frame the whole building (footings to roof) in the window, whatever its shape; refit on resize
    // until the user moves the camera.
    const zMin = -Math.max(...footings.map((f) => f.D), 0)
    const target = new THREE.Vector3(cx, cy, (zMin + H) / 2)
    const radius = 0.5 * Math.hypot(x1 - x0 + 2, y1 - y0 + 2, H - zMin)
    const dir = new THREE.Vector3(1.35, -1.55, 0.95).normalize()
    let userMoved = false
    controls.addEventListener('start', () => (userMoved = true))
    const fit = () => {
      const v = THREE.MathUtils.degToRad(camera.fov) / 2
      const hz = Math.atan(Math.tan(v) * camera.aspect)
      const dist = (radius / Math.sin(Math.min(v, hz))) * 1.08
      camera.position.copy(target).addScaledVector(dir, dist)
      controls.target.copy(target)
      controls.update()
    }

    const render = () => renderer.render(scene, camera)
    controls.addEventListener('change', render)
    const resize = () => {
      const w = el.clientWidth, h = el.clientHeight
      renderer.setSize(w, h, false)
      renderer.domElement.style.width = w + 'px'
      renderer.domElement.style.height = h + 'px'
      camera.aspect = w / Math.max(h, 1)
      camera.updateProjectionMatrix()
      if (!userMoved) fit()
      render()
    }
    const ro = new ResizeObserver(resize)
    ro.observe(el)
    resize()

    three.current = { renderer, scene, camera, controls, picks, slabs: slabObjs, footings: footObjs, render }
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
      three.current = null
    }
  }, [bundle])

  // Colours, selection, visibility.
  useEffect(() => {
    const t = three.current
    if (!t) return
    for (const p of t.picks) {
      const mat = p.mesh.material as THREE.MeshStandardMaterial
      const c = colorBy === 'util' ? utilColor(p.util) : RESULT_COLOR[p.result]
      mat.color.set(selected === p.id ? '#1f4fd1' : c)
      mat.emissive.set(selected === p.id ? '#1f4fd1' : '#000000')
      mat.emissiveIntensity = selected === p.id ? 0.35 : 0
      p.mesh.visible = p.storey <= maxStorey || p.kind === 'footing'
    }
    for (const s of t.slabs) s.visible = showSlabs && (s.userData.level as number) <= maxStorey
    t.render()
  }, [colorBy, selected, showSlabs, maxStorey, bundle])

  const pickAt = (e: React.MouseEvent) => {
    const t = three.current
    if (!t) return null
    const r = t.renderer.domElement.getBoundingClientRect()
    const ndc = new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1)
    const ray = new THREE.Raycaster()
    ray.setFromCamera(ndc, t.camera)
    const hit = ray.intersectObjects(t.picks.filter((p) => p.mesh.visible).map((p) => p.mesh), false)[0]
    return hit ? t.picks.find((p) => p.mesh === hit.object) ?? null : null
  }

  const down = useRef<{ x: number; y: number } | null>(null)
  const counts = useMemo(() => {
    const c = { pass: 0, review: 0, fail: 0 }
    const status = elementStatus(bundle.checks)
    for (const m of [...bundle.model.members, ...bundle.model.footings]) c[status.get(m.id)?.result ?? 'pass']++
    return c
  }, [bundle])

  return (
    <div className="viewer">
      <div
        ref={host}
        className="viewer-canvas"
        onPointerDown={(e) => (down.current = { x: e.clientX, y: e.clientY })}
        onPointerUp={(e) => {
          const d = down.current
          if (d && Math.hypot(e.clientX - d.x, e.clientY - d.y) < 4) onSelect(pickAt(e)?.id ?? null)
        }}
        onPointerMove={(e) => {
          if (e.buttons) return setHover(null)
          const p = pickAt(e)
          const r = host.current!.getBoundingClientRect()
          setHover(p ? { id: p.id, util: p.util, x: e.clientX - r.left, y: e.clientY - r.top } : null)
        }}
        onPointerLeave={() => setHover(null)}
      />
      {hover && (
        <div className="hovertip" style={{ left: hover.x + 12, top: hover.y + 12 }}>
          <span className="mono">{hover.id}</span> · util {hover.util == null ? '—' : hover.util.toFixed(2)}
        </div>
      )}
      <div className="viewer-tools">
        <div className="seg">
          <button className={colorBy === 'util' ? 'on' : ''} onClick={() => setColorBy('util')}>Utilisation</button>
          <button className={colorBy === 'result' ? 'on' : ''} onClick={() => setColorBy('result')}>Result</button>
        </div>
        <label className="check"><input type="checkbox" checked={showSlabs} onChange={(e) => setShowSlabs(e.target.checked)} /> Slabs</label>
        <label className="range">
          Up to storey
          <input type="range" min={1} max={nStoreys} value={Math.min(maxStorey, nStoreys)} onChange={(e) => setMaxStorey(Number(e.target.value))} />
          <span className="mono">{Math.min(maxStorey, nStoreys)}</span>
        </label>
      </div>
      <div className="legend">
        {colorBy === 'util'
          ? UTIL_STOPS.map((s) => (
              <span key={s.at}><i style={{ background: s.color }} />{s.label}</span>
            ))
          : (['pass', 'review', 'fail'] as Result[]).map((r) => (
              <span key={r}><i style={{ background: RESULT_COLOR[r] }} />{r} · {counts[r]}</span>
            ))}
        <span className="muted">Click an element to inspect it · drag to orbit · scroll to zoom</span>
      </div>
    </div>
  )
}
