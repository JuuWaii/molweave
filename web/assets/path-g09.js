import { mountReview } from './path-match.js'
import { fileError, validPreview } from './path-g09-data.js'
import { result } from './path-g09-view.js'

export function mountPathG09(ctx) {
  return mountReview(ctx,{kind:'g09',prefix:'pg',input:'logs',label:'三份日志',
    hint:'每份 .log 或 .out ≤ 2 MiB',fileError,validPreview,result})
}
