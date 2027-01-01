// Root-relative paths only. The caller still enforces same-origin mode,
// rejects redirects and supplies its usual token. Match the bytes sent, not
// the object before JSON serialization. Never retain a data-bearing request.
const revoke=/^\/api\/projects\/[a-f0-9]{32}\/(?:site-grid\/(?:(?:local|compare)-)?revoke|site-energy\/revoke|(?:xtb\/frequencies\/thermo(?:-pair(?:\/pbe0)?)?|doi-finder|reference-updates|complete-model|sibling-energy)\/revoke|metal-spin\/(?:(?:run|compare)-)?revoke)$/
const ticket=/^\{"preview_id":"[A-Za-z0-9_-]{32}"\}$/

const pathTask=/^\{"task_id":"[A-Za-z0-9_-]{32}","sha256":"[0-9a-f]{64}"\}$/
const doiRevoke=/^\/api\/projects\/[a-f0-9]{32}\/(?:literature\/doi|curation\/compare)\/revoke$/
const doiTicket=/^\{"plan_id":"[a-z0-9_-]{1,64}","preview_id":"[A-Za-z0-9_-]{32}"\}$/

export function previewDeparture() {
  let hidden=false,closing=false,discarded=false
  return {
    hide(cleanup) {
      if(hidden) return
      hidden=closing=true
      try {cleanup()} finally {closing=false}
    },
    keep(url,body,file,signal) {
      if(!closing||file||signal||typeof url!=='string'||typeof body!=='string') return false
      if(!((revoke.test(url)||url==='/api/path-seed/revoke'||url==='/api/path-neb/revoke'||url==='/api/path-curvature/revoke'||url==='/api/path-descent/revoke'||url==='/api/path-minima/revoke'||url==='/api/path-g09/revoke'||url==='/api/path-match/revoke')&&ticket.test(body)||
        doiRevoke.test(url)&&doiTicket.test(body)||url==='/api/path-pbe0/forget'&&pathTask.test(body))) return false
      discarded=true
      return true
    },
    restore(persisted) {
      const notify=persisted&&discarded
      hidden=discarded=false
      return notify
    }
  }
}
