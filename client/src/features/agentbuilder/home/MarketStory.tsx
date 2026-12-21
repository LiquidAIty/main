// Entity: Creative Canvas
// Relationship: Previews one Home report with a seekable slide clock, accessible captions and cancellable local video export.
import { useEffect, useRef, useState } from 'react';
import { prepareStory, type PreparedStory, type Story } from './storyRenderer';
import { exportStory } from './exportStory';

export default function MarketStory({story,close}:{story:Story;close:()=>void}) {
  const dialog=useRef<HTMLDialogElement>(null);
  const screen=useRef<HTMLCanvasElement>(null);
  const [movie,setMovie]=useState<PreparedStory>();
  const [playing,setPlaying]=useState(false);
  const [error,setError]=useState('');
  const [time,setTime]=useState(0);
  const [progress,setProgress]=useState<number|null>(null);
  const [url,setUrl]=useState('');
  const exportTask=useRef<AbortController|null>(null);
  useEffect(()=>{
    const controller=new AbortController();
    const panel=dialog.current!;
    let loaded:PreparedStory|undefined;
    panel.showModal();
    prepareStory(story,controller.signal).then(result=>{
      if(controller.signal.aborted){result.dispose();return}
      loaded=result;setMovie(result);
    }).catch(e=>{if(!controller.signal.aborted)setError(e.message)});
    return ()=>{
      controller.abort();exportTask.current?.abort();loaded?.dispose();panel.close();
    };
  },[story]);
  useEffect(()=>()=>{if(url)URL.revokeObjectURL(url)},[url]);
  useEffect(()=>{
    if (!movie || !playing) return;
    const origin=performance.now()-time*1000;
    let request=0;
    const tick=(now:number)=>{
      const next=Math.min(movie.duration,Math.max(0,(now-origin)/1000));
      setTime(next);
      if(next===movie.duration)setPlaying(false);
      else request=requestAnimationFrame(tick);
    };
    request=requestAnimationFrame(tick);
    return ()=>cancelAnimationFrame(request);
  },[playing,movie]);
  useEffect(()=>{ if(movie && screen.current)movie.render(screen.current,time) },[movie,time]);
  const encode=async()=>{
    if(!movie||exportTask.current)return;
    const task=new AbortController();
    exportTask.current=task;
    setPlaying(false);setProgress(0);setError('');setUrl('');
    try{
      const result=await exportStory(movie,task.signal,setProgress);
      if(!task.signal.aborted)setUrl(URL.createObjectURL(result));
    } catch(e){if(!task.signal.aborted)setError(e instanceof Error?e.message:'Export failed.')}
    finally {exportTask.current=null;setProgress(null)}
  };
  const frame=(movie?.steps.find(s=>time<s.end)??movie?.steps.at(-1))?.frame;
  const button={border:'1px solid #a6d3cf55',background:'#16302f',borderRadius:8,padding:'8px 14px',color:'#e2efed',cursor:'pointer'};
  return <dialog ref={dialog} aria-label="Report video" onCancel={e=>{e.preventDefault();close()}}
    onKeyDown={e=>e.stopPropagation()} onPointerDown={e=>e.stopPropagation()}
    style={{position:'fixed',margin:'auto',width:'min(94vw,1180px)',padding:14,border:'1px solid #b6e6de42',borderRadius:14,
      background:'#10191c',color:'#edf4ef',boxShadow:'0 20px 72px #0009'}}>
    <div style={{display:'flex',alignItems:'center',justifyContent:'space-between',gap:12,marginBottom:10}}>
      <strong>{story.frames[0].name || 'Report'}</strong>
      <button type="button" style={button} onClick={close}>Close</button>
    </div>
    {error && <p role="alert">{error}</p>}
    {!movie && !error && <p role="status">Preparing slides…</p>}
    {movie && <>
      <canvas width={1280} height={720} ref={screen} aria-label={frame?.name} role="img"
        style={{width:'100%',maxHeight:'68vh',objectFit:'contain',display:'block'}}/>
      <span className="sr-only" aria-live="polite">{frame?.name} {frame?.caption}</span>
      <input type="range" aria-label="Video position" min={0} max={movie.duration} step={.05} value={time}
        onChange={e=>{setPlaying(false);setTime(Number(e.target.value))}} style={{width:'100%',accentColor:'#87d2c1'}}/>
      <div style={{display:'flex',flexWrap:'wrap',gap:10,alignItems:'center',fontVariantNumeric:'tabular-nums'}}>
        <button type="button" style={button} disabled={progress!==null} onClick={()=>{
          if(time>=movie.duration)setTime(0);
          setPlaying(!playing);
        }}>{playing?'Pause':time>=movie.duration?'Replay':'Play'}</button>
        <span>{Math.floor(time)} / {movie.duration} s</span>
        {movie.flat&&<span>WebGL unavailable · fade transitions</span>}
        <span style={{flex:1}}/>
        {url && <a href={url} download={(story.frames[0].name||'Report')+'.mp4'} style={{color:'#97e0d0'}}>Download MP4</a>}
        {progress===null?<button type="button" style={button} onClick={()=>void encode()}>Export MP4</button>:
          <button type="button" style={button} onClick={()=>exportTask.current?.abort()}>Cancel export · {progress}%</button>}
      </div>
    </>}
  </dialog>;
}
