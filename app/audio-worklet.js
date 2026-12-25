// One 20 ms G.711 A-law payload per message. Resample at the browser's device clock.
function alaw(value) {
  const pcm=Math.max(-32768,Math.min(32767,Math.round(value*32768)))
  const mag=pcm<0 ? -1-pcm : pcm
  const exponent=Math.max(0,24-Math.clz32(mag))
  return ((exponent<<4)|((mag>>Math.max(4,exponent+3))&15))^(pcm<0?0x55:0xd5)
}
function linear(code) {
  const a=code^0x55, exponent=(a>>4)&7
  const mag=((a&15)*16+8+(exponent?256:0))<<Math.max(0,exponent-1)
  return (a&128?mag:-mag)/32768
}
class Pcma extends AudioWorkletProcessor {
  constructor(){
    super()
    this.queue=[]
    this.packet=new Uint8Array(160)
    this.sent=this.phase=this.sum=this.count=this.offset=0
    this.playing=false
    this.port.onmessage=({data})=>{
      if(data==='clear'){this.queue=[];this.offset=0;this.playing=false;return}
      this.queue.push(new Uint8Array(data))
      if(this.queue.length>7)this.queue.shift()
      if(this.queue.length>=2)this.playing=true
    }
  }
  process(inputs,outputs){
    const input=inputs[0][0], output=outputs[0][0]
    for(let i=0;i<output.length;i++){
      if(input){this.sum+=input[i];this.count++}
      output[i]=this.playing?linear(this.queue[0][this.offset]):0
      this.phase+=8000
      if(this.phase<sampleRate)continue
      this.phase-=sampleRate
      if(this.playing && ++this.offset===160){
        this.offset=0
        this.queue.shift()
        if(!this.queue.length)this.playing=false
      }
      if(this.count){
        this.packet[this.sent++]=alaw(this.sum/this.count)
        this.sum=this.count=0
        if(this.sent===160){
          this.port.postMessage(this.packet.buffer)
          this.sent=0
        }
      } else this.sent=0
    }
    return true
  }
}
registerProcessor('pcma',Pcma)
