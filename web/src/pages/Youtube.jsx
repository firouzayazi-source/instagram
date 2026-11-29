import React, { useEffect, useState } from 'react'
import { api, fa } from '../api.js'

const PRIV = [['public', 'عمومی'], ['unlisted', 'فقط با لینک'], ['private', 'خصوصی']]
const ST = { pending: '⏳ منتظر تأیید', uploading: '📤 در حال بارگذاری', done: '✅ در یوتیوب', skipped: '✖️ رد شد', failed: '⚠️ خطا' }

// یوتیوب (۸ آذر ۱۴۰۵): ریلزهای اینستاگرام ← یوتیوب شورتس، با تأیید صاحب پیج
export default function Youtube() {
  const [st, setSt] = useState(null)
  const [vids, setVids] = useState(null)
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  async function load(check = false) {
    try { setSt(await api.fresh(`/api/ai/youtube${check ? '?check=1' : ''}`)) } catch (e) { setMsg(e.message) }
  }
  useEffect(() => {
    load(true)
    api.get('/api/ai/youtube/videos').then(setVids).catch((e) => setMsg(e.message))
  }, [])
  async function save(patch) {
    setBusy(true); setMsg('')
    try { const s = await api.put('/api/ai/youtube', patch); setSt({ ...st, settings: s }); setMsg('ذخیره شد ✅') }
    catch (e) { setMsg(e.message) }
    setBusy(false)
  }
  async function upload(id) {
    setMsg('')
    try {
      await api.post(`/api/ai/youtube/${id}/upload`, {})
      setVids(vids.map((v) => (v.id === id ? { ...v, status: 'uploading' } : v)))
      setMsg('بارگذاری شروع شد؛ یکی دو دقیقه طول می‌کشد و نتیجه در تلگرام هم می‌آید.')
    } catch (e) { setMsg(e.message) }
  }
  if (!st) return <div className="empty">{msg || 'در حال بارگذاری…'}</div>
  const s = st.settings
  const ch = st.channel
  return (
    <>
      <section className="card">
        <h2>📺 یوتیوب شورتس</h2>
        {ch && (ch.ok
          ? <p className="muted" style={{ margin: 0 }}>✅ کانال وصل: <b>{ch.title}</b>{ch.subscribers ? ` · ${fa(ch.subscribers)} مشترک` : ''}{ch.videos ? ` · ${fa(ch.videos)} ویدیو` : ''}</p>
          : <p className="err" style={{ margin: 0 }}>کانال یوتیوب وصل نیست ({ch.error}). در داشبورد Composio (همان حسابی که کلیدش روی سرور است) بخش Connected Accounts ← YouTube را وصل کنید و این صفحه را تازه کنید.</p>)}
        <label className="switch" style={{ marginTop: 10 }}>
          <input type="checkbox" checked={s.enabled} disabled={busy} onChange={() => save({ enabled: !s.enabled })} /><span />
          {s.enabled ? ' روشن: ریلزهای تازه دیده می‌شوند' : ' خاموش'}
        </label>
        <div className="field" style={{ marginTop: 10 }}>
          <label>ریلز تازه</label>
          <div className="chips">
            <button type="button" className={`chip ${s.mode === 'ask' ? 'active' : ''}`} onClick={() => save({ mode: 'ask' })}>اول از من بپرس (تلگرام)</button>
            <button type="button" className={`chip ${s.mode === 'auto' ? 'active' : ''}`} onClick={() => save({ mode: 'auto' })}>خودکار بارگذاری کن</button>
          </div>
        </div>
        <div className="field">
          <label>نمایش در یوتیوب</label>
          <div className="chips">
            {PRIV.map(([k, l]) => <button key={k} type="button" className={`chip ${s.privacy === k ? 'active' : ''}`} onClick={() => save({ privacy: k })}>{l}</button>)}
          </div>
        </div>
        <div className="field">
          <label>پانویس توضیح هر ویدیو</label>
          <textarea rows={2} defaultValue={s.footer} onBlur={(e) => e.target.value !== s.footer && save({ footer: e.target.value })} />
        </div>
        <div className="field">
          <label>برچسب‌ها (با ویرگول)</label>
          <input defaultValue={(s.tags || []).join('، ')} onBlur={(e) => save({ tags: e.target.value.split(/[،,]/).map((t) => t.trim()).filter(Boolean) })} />
        </div>
        <p className="muted" style={{ fontSize: 13 }}>عنوان از خط اول کپشن ریلز ساخته می‌شود و «#Shorts» می‌گیرد؛ توضیح همان کپشن کامل با پانویس بالاست. فقط ریلزهای بعد از روشن کردن خودکار دیده می‌شوند؛ قدیمی‌ها را از فهرست زیر دستی بفرستید.</p>
        {msg && <p className={msg.includes('✅') || msg.includes('شروع') ? 'muted' : 'err'}>{msg}</p>}
      </section>
      <section className="card">
        <h2>🎬 ریلزهای اخیر</h2>
        {!vids ? <div className="empty">در حال بارگذاری…</div> : !vids.length ? <div className="empty">ریلزی پیدا نشد.</div> : vids.map((v) => (
          <div key={v.id} style={{ display: 'flex', gap: 10, alignItems: 'center', padding: '8px 0', borderBottom: '1px solid var(--line, #e3e6ea)' }}>
            {v.thumb ? <img src={v.thumb} alt="" style={{ width: 44, height: 64, objectFit: 'cover', borderRadius: 8 }} /> : null}
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{v.title}</div>
              <div className="muted" style={{ fontSize: 12 }}>
                {ST[v.status] || 'هنوز فرستاده نشده'}
                {v.video_id && <> · <a href={`https://youtube.com/shorts/${v.video_id}`} target="_blank" rel="noreferrer">دیدن</a></>}
              </div>
            </div>
            {v.status !== 'done' && v.status !== 'uploading' && <button type="button" className="btn sm" onClick={() => upload(v.id)}>بفرست به یوتیوب</button>}
          </div>
        ))}
        {st.posts?.some((p) => p.status === 'failed') && <p className="err" style={{ fontSize: 13 }}>آخرین خطا: {st.posts.find((p) => p.status === 'failed').error}</p>}
      </section>
    </>
  )
}
