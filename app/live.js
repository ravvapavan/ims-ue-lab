// Per-UE browser controls. No device access until a user clicks a source button.
function liveControls(section,id){
  const box=document.createElement('div')
  box.hidden=true
  box.className='devices'
  box.innerHTML=`<div class="row"><b>Browser media</b><span></span></div>
    <div class="sources"><button type="button" class="sub">Start mic</button>
    <button type="button" class="sub">Start camera</button>
    <button type="button" class="sub">Listen</button></div>
    <video muted playsinline hidden aria-label="Local camera preview"></video>
    <div class="hint">Use headphones or listen on just one UE to prevent feedback.</div>
    <output role="alert"></output>`
  section.querySelector('nav').after(box)
  const [mic,cam,speaker]=box.querySelectorAll('button')
  const local=box.querySelector('video'),error=box.querySelector('output')
  let videoSession=null
  let call='',ws=null,context,node,input,streamAudio,streamVideo,timer,listen=false,pending=false
  function refresh(){
    for(const [button,on,yes,no] of [[mic,streamAudio,'Stop mic','Start mic'],[cam,streamVideo,'Use pattern','Start camera'],[speaker,listen,'Mute speaker','Listen']]){
      button.textContent=on?yes:no
      button.setAttribute('aria-pressed',String(!!on))
      button.disabled=pending&&!on
    }
  }
  function send(data){
    if(ws?.readyState===WebSocket.OPEN)ws.send(data)
  }
  function stopMic(){
    input?.disconnect()
    input=null
    streamAudio?.getTracks().forEach(t=>t.stop())
    streamAudio=null
    send('mute')
  }
  function stopCam(){
    clearInterval(timer)
    streamVideo?.getTracks().forEach(t=>t.stop())
    streamVideo=null
    local.srcObject=null
    local.hidden=true
    send('pattern')
  }
  function release(){
    if(!streamAudio&&!listen){
      node?.disconnect()
      node=null
      context?.close()
      context=null
    }
    if(!streamAudio&&!streamVideo&&!listen&&!pending){
      const old=ws
      ws=null
      old?.close()
    }
    refresh()
  }
  function stop(){
    pending=listen=false
    stopMic()
    stopCam()
    release()
  }
  function connect(){
    if(ws?.readyState===WebSocket.OPEN)return Promise.resolve()
    return new Promise((resolve,reject)=>{
      const client=ws=new WebSocket((location.protocol==='https:'?'wss://':'ws://')+location.host+'/media/'+id+'?call='+encodeURIComponent(call))
      client.binaryType='arraybuffer'
      client.onopen=resolve
      client.onmessage=e=>{if(listen)node?.port.postMessage(e.data,[e.data])}
      client.onclose=()=>{
        if(client===ws){
          stop()
          error.textContent='Browser media disconnected. Check other tabs and retry.'
        }
        reject(Error('Cannot connect browser media. Check the call and other tabs.'))
      }
    })
  }
  async function audio(){
    if(context){await context.resume();return}
    const ctx=context=new AudioContext({latencyHint:'interactive'})
    await ctx.resume()
    await ctx.audioWorklet.addModule('/audio-worklet.js')
    if(ctx!==context)return
    node=new AudioWorkletNode(ctx,'pcma',{outputChannelCount:[1],channelCount:1,channelCountMode:'explicit'})
    node.port.onmessage=e=>{if(streamAudio&&ws?.bufferedAmount<600000)send(e.data)}
    node.connect(ctx.destination)
  }
  async function start(kind){
    if(!call||pending)return
    const session=call,cameraSession=videoSession
    pending=true
    error.textContent=''
    refresh()
    let stream
    try{
      if(!isSecureContext)throw Error('Open this page on localhost or HTTPS.')
      if(kind!=='speaker'&&!navigator.mediaDevices?.getUserMedia)throw Error('Device access unavailable. Try Chrome on localhost.')
      const ready=kind==='camera'?Promise.resolve():audio()
      const opening=connect()
      await Promise.all([ready,opening])
      if(session!==call||!pending||(kind==='camera'&&cameraSession!==videoSession))return
      if(kind==='speaker'){listen=true;send('listen');return}
      stream=await navigator.mediaDevices.getUserMedia(kind==='camera'?
        {video:{width:{ideal:480},height:{ideal:270},frameRate:{ideal:15}}}:
        {audio:{echoCancellation:true,noiseSuppression:true,channelCount:1}})
      if(session!==call||!pending||(kind==='camera'&&cameraSession!==videoSession)||ws?.readyState!==WebSocket.OPEN){
        stream.getTracks().forEach(t=>t.stop())
        return
      }
      const track=stream.getTracks()[0]
      if(kind==='mic'){
        streamAudio=stream
        input=context.createMediaStreamSource(stream)
        input.connect(node)
        track.onended=()=>{if(streamAudio===stream){stopMic();release()}}
      }else{
        streamVideo=stream
        track.onended=()=>{if(streamVideo===stream){stopCam();release()}}
        local.srcObject=stream
        local.muted=true
        local.hidden=false
        await local.play()
        if(streamVideo!==stream)return
        const canvas=document.createElement('canvas')
        canvas.width=480;canvas.height=270
        const ctx=canvas.getContext('2d',{willReadFrequently:true})
        timer=setInterval(()=>{
          if(local.readyState<2||!ws||ws.bufferedAmount>32000)return
          const w=local.videoWidth,h=local.videoHeight,scale=Math.max(480/w,270/h)
          ctx.drawImage(local,(480-w*scale)/2,(270-h*scale)/2,w*scale,h*scale)
          send(ctx.getImageData(0,0,480,270).data.buffer)
        },1000/15)
      }
    }catch(e){
      stream?.getTracks().forEach(t=>t.stop())
      if(session!==call)return
      if(kind==='mic')stopMic()
      if(kind==='camera')stopCam()
      error.textContent=e.name==='NotAllowedError'?'Permission denied. Check browser device permissions.':e.message
    }finally{
      if(session===call){pending=false;release()}
    }
  }
  mic.onclick=()=>{if(!streamAudio)return start('mic');stopMic();release()}
  cam.onclick=()=>{if(!streamVideo)return start('camera');stopCam();release()}
  speaker.onclick=()=>{if(!listen)return start('speaker');listen=false;send('quiet');node?.port.postMessage('clear');release()}
  window.addEventListener('pagehide',()=>{call='';stop()})
  return s=>{
    const next=s.state==='Connected'&&!s.held&&!s.remote_held?s.call_id:''
    if(call!==next){stop();call=next;error.textContent=''}
    box.hidden=!call
    const nextVideo=s.video?.ssrc??null
    if(videoSession!==nextVideo){
      videoSession=nextVideo
      if(streamVideo){stopCam();release()}
    }
    cam.hidden=!s.video
    box.querySelector('span').textContent=[s.live.microphone?'Mic live':'Silence',s.video?(s.live.camera?'Camera live':'Test pattern'):null,s.live.speaker?'Listening':null].filter(Boolean).join(' · ')
  }
}
