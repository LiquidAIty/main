/**
 * Entity: Trading
 * Relationship: Shares study-specific color ramps across the Parametric terrain, matrix, legend and drawer previews.
 */
import {useState} from 'react';

const clamp=(v:number,low:number,high:number)=>Math.max(low,Math.min(high,v));
const neutral=[34,42,57];
const blue=[neutral,[21,62,137],[25,105,206],[51,161,240],[98,206,255],[189,241,255]];
const aqua=[neutral,[5,100,96],[6,170,144],[34,230,186],[160,255,221]];
const loss=[neutral,[104,32,43],[158,42,50],[200,60,57],[235,92,77],[255,154,130]];
export const profitKeys=new Set(['session_net','cumulative_net','realized_pnl','pnl']);
export function elevationColor(value:number,maximum:number,green=false){
  const ramp=value<0?loss:green?aqua:blue;
  const magnitude=clamp(Math.abs(value)/(maximum||1),0,1);
  const at=Math.pow(magnitude,.73)*(ramp.length-1),i=Math.min(ramp.length-2,Math.floor(at));
  return ramp[i].map((v,j)=>Math.round(v+(ramp[i+1][j]-v)*(at-i)));
}

type Mode='single'|'dual';
type Choice={name:string;custom:string[]};
type Settings={mode:Mode;single:Choice;dual:Choice};
type Scale={low:number;high:number;valueAt:(t:number)=>number;fraction:(value:number)=>number};
const presets:Record<Mode,Record<string,string[]>>={
  dual:{
    'Red / Ice Blue':['#ff9a82','#222a39','#222a39','#bdf1ff'],
    'Red / Green':['#ff9a82','#222a39','#222a39','#a0ffdd'],
    'Orange / Blue':['#ffad55','#472f26','#162f56','#70cbff'],
    'Purple / Cyan':['#da9aff','#342044','#102e40','#5df5ff'],
  },
  single:{'Single Blue':['#102755','#bdf1ff'],'Single Cyan':['#0c3641','#73f7ff']},
};
const defaults:Settings={
  mode:'dual',
  dual:{name:'Red / Ice Blue',custom:presets.dual['Red / Ice Blue']},
  single:{name:'Single Blue',custom:presets.single['Single Blue']},
};
const swatches={single:['Low value','High value'],dual:['Maximum loss','Near-zero loss','Near-zero profit','Maximum profit']};
const shortLabels={single:['Low','High'],dual:['Loss','Near 0−','Near 0+','Profit']};

function readSettings(key?:string):Settings{
  if(!key)return defaults;
  try{
    const saved=JSON.parse(localStorage.getItem(key)??'null');
    if(!saved||!['single','dual'].includes(saved.mode))return defaults;
    for(const mode of ['dual','single'] as const){
      const choice=saved[mode];
      if(!choice||!Object.hasOwn(presets[mode],choice.name)&&choice.name!=='Custom'||
        !Array.isArray(choice.custom)||choice.custom.length!==swatches[mode].length||
        !choice.custom.every((v:unknown)=>typeof v==='string'&&/^#[a-f0-9]{6}$/i.test(v)))return defaults;
    }
    return saved;
  }catch{return defaults;}
}

export function useStudyPalette(scope?:string){
  const key=scope&&scope+'-palette';
  const [state,set]=useState(()=>({key,settings:readSettings(key)}));
  const [unsaved,warn]=useState(false);
  if(state.key!==key){
    set({key,settings:readSettings(key)});
    warn(false);
  }
  function change(next:Settings){
    set({key,settings:next});
    if(!key)return;
    try{localStorage.setItem(key,JSON.stringify(next));warn(false);}catch{warn(true);}
  }
  return {settings:state.settings,change,unsaved,reset:()=>change(defaults)};
}

const rgb=(hex:string)=>[1,3,5].map(i=>parseInt(hex.slice(i,i+2),16));
const mix=(a:number[],b:number[],t:number)=>a.map((v,i)=>Math.round(v+(b[i]-v)*t));
function ramp(mode:Mode,choice:Choice,scale?:Scale){
  const [a,b,c,d]=(presets[mode][choice.name]??choice.custom).map(rgb);
  return (t:number)=>{
    const level=clamp(t,0,1);
    if(mode==='single')return mix(a,b,level);
    const amount=scale?scale.valueAt(level):2*level-1;
    const magnitude=scale?(amount<0?-scale.low:scale.high):1;
    if(choice.name==='Red / Ice Blue'||choice.name==='Red / Green')
      return elevationColor(amount,magnitude,choice.name==='Red / Green');
    const progress=clamp(Math.abs(amount)/(magnitude||1),0,1);
    return amount<0?mix(b,a,progress):amount>0?mix(c,d,progress):mix(b,c,.5);
  };
}
const css=(color:number[])=>'rgb('+color.join(',')+')';
function gradient(color:(t:number)=>number[],steps:number,zero?:number){
  const stops=Array.from({length:steps+1},(_,i)=>i/steps);
  if(zero!=null&&zero>0&&zero<1)stops.push(zero);
  return 'linear-gradient(90deg,'+stops.sort((a,b)=>a-b).map(t=>css(color(t))+' '+100*t+'%').join(',')+')';
}

export function palette(scale:Scale|undefined,settings:Settings=defaults,signed:boolean){
  const mode=signed?settings.mode:'single';
  const color=scale?ramp(mode,settings[mode],scale):()=>[144,189,203];
  return {color,css:(t:number)=>css(color(t)),gradient:gradient(color,512,scale?.fraction(0))};
}

export function PaletteControls({state,signed}:{state:ReturnType<typeof useStudyPalette>;signed:boolean}){
  const {settings,change,unsaved}=state;
  const mode=signed?settings.mode:'single';
  const choice=settings[mode];
  const values=presets[mode][choice.name]??choice.custom;
  function choose(name:string,custom=choice.custom){
    change({...settings,[mode]:{name,custom}});
  }
  return <div className="surface-palette" role="group" aria-label="Color gradient">
    <div className="palette-modes">
      {(['single','dual'] as const).map(m=><button key={m} type="button" aria-pressed={mode===m}
        disabled={!signed&&m==='dual'} title={m==='dual'?'Two gradients meeting at zero for signed values':'One gradient across the range'}
        onClick={()=>change({...settings,mode:m})}>{m==='dual'?'Dual gradient':'Single gradient'}</button>)}
    </div>
    <div className="palette-previews">
      {[...Object.keys(presets[mode]),'Custom'].map(name=><button type="button" key={name}
        aria-pressed={name===choice.name} onClick={()=>choose(name)}>
        <i style={{background:gradient(ramp(mode,{...choice,name}),32)}}/>{name}
      </button>)}
    </div>
    <div className="palette-swatches">{values.map((v,i)=><label key={swatches[mode][i]} title={swatches[mode][i]}>
      <input type="color" value={v} aria-label={swatches[mode][i]}
        onChange={event=>choose('Custom',values.map((old,j)=>i===j?event.target.value:old))}/>
      {shortLabels[mode][i]}
    </label>)}</div>
    {unsaved&&<small role="status">This browser could not save the palette.</small>}
  </div>;
}
