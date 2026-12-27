// Export menu: every format of the current run, grouped as BIM, 2D documentation, 3D and data.
import { useEffect, useState } from 'react'
import type { Backend, ExportFormat } from '../api/client'

const HINT: Record<string, string> = {
  ifc: 'architecture + structure, georeferenced', bcf: 'failing and review checks as issues', revit: 'for the Revit add-in: native RVT elements',
  dxf: 'model space + A3 layouts', dwg: 'same drawings, AutoCAD', pdf: 'site, foundations, plans, section, elevation',
  png: 'the sheets as images', glb: 'Blender, Twinmotion, Unreal, web', obj: '3ds Max, Lumion, SketchUp, Rhino',
  fbx: '3ds Max, Lumion, Enscape, Unity', '3ds': '3ds Max', xlsx: 'areas, schedules, concrete, actions, checks',
  csv: 'the same tables', json: 'for scripts and MCP clients', md: 'the calculation report', all: 'every format above',
}

export default function ExportMenu({ backend, runId, onClose }: { backend: Backend; runId: string; onClose: () => void }) {
  const [formats, setFormats] = useState<ExportFormat[]>([])
  useEffect(() => { backend.exportCatalogue().then(setFormats).catch(() => setFormats([])) }, [backend])
  const groups = [...new Set(formats.map((f) => f.group))]
  const live = backend.mode === 'live' && !!backend.exportUrl
  return (
    <div className="export-menu" role="dialog" aria-label="Export">
      <div className="export-head">
        <b>Export run {runId}</b>
        <button className="link-btn" onClick={onClose} aria-label="Close">×</button>
      </div>
      {!live && <p className="note">Exports are written by the live engine (IfcOpenShell, ezdxf, cairo, Assimp). Run the API and the web app to download them; the preview lists what you get.</p>}
      {groups.map((g) => (
        <div key={g} className="export-group">
          <h4>{g}</h4>
          {formats.filter((f) => f.group === g).map((f) => (
            live && f.available
              ? <a key={f.fmt} className="export-item" href={backend.exportUrl!(runId, f.fmt)} download onClick={onClose}>
                  <span>{f.label}</span><small>{HINT[f.fmt]}</small>
                </a>
              : <div key={f.fmt} className="export-item off" title={f.note}>
                  <span>{f.label}</span><small>{live ? f.note : HINT[f.fmt]}</small>
                </div>
          ))}
        </div>
      ))}
    </div>
  )
}
