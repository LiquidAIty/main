// Entity: Creative Canvas
// Relationship: Encodes the same timestamped Home presentation frames locally and returns only a finalized MP4.
import type { PreparedStory } from './storyRenderer';

export async function exportStory(story:PreparedStory, signal:AbortSignal, progress:(percent:number)=>void) {
  const {Output,Mp4OutputFormat,BufferTarget,CanvasSource,canEncodeVideo}=await import('mediabunny');
  const fps=24,bitrate=4_000_000;
  const canvas=document.createElement('canvas');
  canvas.width=1280; canvas.height=720;
  if(!await canEncodeVideo('avc',{width:canvas.width,height:canvas.height,bitrate}))
    throw Error('This browser cannot encode H.264. You can still present the report.');
  const target=new BufferTarget();
  const output=new Output({format:new Mp4OutputFormat(),target});
  const source=new CanvasSource(canvas,{codec:'avc',bitrate});
  output.addVideoTrack(source,{frameRate:fps});
  const count=story.duration*fps;
  signal.throwIfAborted();
  await output.start();
  try {
    for(let frame=0;frame<count;frame++){
      signal.throwIfAborted();
      story.render(canvas,frame/fps);
      await source.add(frame/fps,1/fps);
      if(frame%6===0) progress(Math.floor(100*frame/count));
    }
    signal.throwIfAborted();
    await output.finalize();
  } catch(error) {
    await output.cancel().catch(()=>{});
    throw error;
  }
  signal.throwIfAborted();
  if(!target.buffer?.byteLength) throw Error('No video was produced.');
  return new Blob([target.buffer],{type:'video/mp4'});
}
