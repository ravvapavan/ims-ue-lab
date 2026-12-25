// Share one incoming frame stream across the panels on this dashboard.
const screenFeeds = new Map()
function screenSocket(host, action, member, session=''){
  const url=new URL('/media/'+host.id+'/'+action,location.href)
  url.protocol=location.protocol==='https:'?'wss:':'ws:'
  url.search=new URLSearchParams({conference:host.conference.id,member,session})
  return new WebSocket(url)
}
function watchScreen(host,img){
  const id=host.conference.screen.id
  let feed=screenFeeds.get(id)
  if(!feed){
    feed={images:new Set(),src:null}
    screenFeeds.set(id,feed)
    const connect=()=>{
      if(!feed.images.size)return
      const ws=feed.socket=screenSocket(host,'watch','host',id)
      ws.onmessage=({data})=>{
        if(!feed.images.size)return
        const old=feed.src
        feed.src=URL.createObjectURL(new Blob([data],{type:'image/jpeg'}))
        for(const target of feed.images)target.src=feed.src
        if(old)URL.revokeObjectURL(old)
      }
      ws.onclose=()=>{if(feed.images.size)setTimeout(connect,1000)}
    }
    queueMicrotask(connect)
  }
  feed.images.add(img)
  if(feed.src)img.src=feed.src
  return ()=>{
    img.removeAttribute('src')
    feed.images.delete(img)
    if(!feed.images.size){
      screenFeeds.delete(id)
      feed.socket?.close()
      if(feed.src)URL.revokeObjectURL(feed.src)
    }
  }
}

function screenControls(viewer){
  const box=document.createElement('div')
  box.className='screen'
  box.hidden=true
  box.innerHTML='<div class="row"><span></span><button type="button">Share screen</button></div><output role="status"></output><img hidden alt="Shared screen" title="Click for full screen" tabindex="0">'
  viewer.before(box)
  const button=box.querySelector('button'), label=box.querySelector('span')
  const image=box.querySelector('img'), message=box.querySelector('output')
  image.onclick=()=>document.fullscreenElement?document.exitFullscreen():image.requestFullscreen?.()
  image.onkeydown=e=>{if(e.key==='Enter')image.click()}
  let host,member,identity,active,release,source
  function stop(){
    const old=source
    source=null
    if(!old)return
    clearInterval(old.timer)
    clearTimeout(old.timeout)
    old.stream?.getTracks().forEach(t=>t.stop())
    old.socket?.close()
    if(old.video)old.video.srcObject=null
  }
  window.addEventListener('pagehide',stop)
  async function start(){
    if(!isSecureContext||!navigator.mediaDevices?.getDisplayMedia){
      message.textContent='Use a browser with screen capture on HTTPS or localhost.'
      return
    }
    const job=source={}
    message.textContent=''
    refresh()
    try{
      const stream=await navigator.mediaDevices.getDisplayMedia({video:true,audio:false})
      if(source!==job){stream.getTracks().forEach(t=>t.stop());return}
      job.stream=stream
      job.timeout=setTimeout(()=>{
        if(source===job){stop();message.textContent='Screen connection timed out. Try again.'}
      },15000)
      const track=stream.getVideoTracks()[0]
      track.onended=()=>{if(source===job)stop()}
      const video=job.video=document.createElement('video')
      video.muted=true
      video.playsInline=true
      video.srcObject=stream
      await video.play()
      if(source!==job)return
      const canvas=document.createElement('canvas'), ctx=canvas.getContext('2d')
      const ws=job.socket=screenSocket(host,'present',member.id)
      ws.onclose=()=>{
        if(source!==job)return
        stop()
        message.textContent=job.id?'Screen sharing ended.':'Unable to share. Check the conference and current presenter.'
      }
      ws.onmessage=({data})=>{
        if(source!==job||job.id)return
        clearTimeout(job.timeout)
        job.id=data
        job.timer=setInterval(()=>{
          if(job.encoding||ws.readyState!==1||ws.bufferedAmount>250000||video.readyState<2)return
          const scale=Math.min(1,1280/video.videoWidth,720/video.videoHeight)
          canvas.width=Math.max(1,Math.round(video.videoWidth*scale))
          canvas.height=Math.max(1,Math.round(video.videoHeight*scale))
          ctx.drawImage(video,0,0,canvas.width,canvas.height)
          job.encoding=true
          canvas.toBlob(blob=>{
            job.encoding=false
            if(source!==job||ws.readyState!==1||!blob)return
            if(blob.size>480*1024){message.textContent='Frame too large. Share a smaller window.';return}
            ws.send(blob)
          },'image/jpeg',.72)
        },150)
      }
    }catch(e){
      if(source!==job)return
      stop()
      message.textContent=e.name==='NotAllowedError'?'Screen selection cancelled or denied.':e.message
    }
  }
  function refresh(){
    const conf=host?.conference
    if(!conf||!member)return
    const presenter=conf.members.find(p=>p.id===conf.screen?.member)
    const mine=presenter?.id===member.id
    label.textContent=presenter?'Screen · '+presenter.number:source?'Starting screen share…':'Screen sharing'
    button.disabled=!!presenter&&!mine
    button.textContent=mine||source?'Stop screen sharing':presenter?'Screen in use':'Share screen'
    button.className=mine||source?'end':'sub'
  }
  button.onclick=async()=>{
    if(source){stop();refresh();return}
    const conf=host.conference
    if(!conf.screen)return start()
    if(conf.screen.member===member.id){
      try{await api(host.id,'stopscreen',{conference_id:conf.id,member:member.id,session:conf.screen.id})}
      catch(e){message.textContent=e.message}
    }
  }
  return (next,person)=>{
    const conf=next?.conference
    const key=conf&&person?conf.id+'/'+person.id:null
    if(identity!==key){stop();message.textContent='';identity=key}
    host=next
    member=person
    box.hidden=!key
    const session=key&&conf.screen?.id
    if(active!==session){
      release?.()
      release=null
      active=session
      image.hidden=!session
      if(session){
        message.textContent=''
        release=watchScreen(host,image)
      }
    }
    refresh()
  }
}
