// Exercise capture and playback at common hardware sample rates without device access.
const vm=require('node:vm'),fs=require('node:fs'),assert=require('node:assert/strict')
for(const sampleRate of [44100,48000]){
  const messages=[]
  let processor
  vm.runInNewContext(fs.readFileSync('app/audio-worklet.js','utf8'),{
    sampleRate,
    AudioWorkletProcessor:class{port={postMessage:data=>messages.push(new Uint8Array(data))}},
    registerProcessor(name,C){processor=new C()}
  })
  const block=128,decoded=[]
  for(let i=0;i<sampleRate;i+=block){
    const input=Float32Array.from({length:block},(_,j)=>0.5*Math.sin(2*Math.PI*400*(i+j)/sampleRate))
    processor.process([[input]],[[new Float32Array(block)]])
  }
  assert.equal(messages.length,50)
  for(const data of messages.slice(0,5)){
    assert.equal(data.length,160)
    processor.port.onmessage({data:data.buffer})
  }
  for(let i=0;i<sampleRate/10;i+=block){
    const out=new Float32Array(block)
    processor.process([[]],[[out]])
    decoded.push(...out)
  }
  const rms=Math.sqrt(decoded.reduce((v,x)=>v+x*x,0)/decoded.length)
  assert.ok(rms>0.32&&rms<0.37)
  console.log('PASS',sampleRate,'Hz · 50 PCMA packets/s · decoded RMS',rms.toFixed(3))
}
