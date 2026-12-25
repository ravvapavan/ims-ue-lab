// Adapted from the GSMA Terminals demo (Apache-2.0). See NOTICE.
// Substitute a per-UE browser adapter for Android dsBridge and SDK callbacks.
export function sketchDemo(dataChannel, bridge) {
  return {
    dataChannel, imsDCStatus:0,
    openSketchBoard(){ bridge("openSketchBoard",{}) },
    closeSketchBoard(){ bridge("closeSketchBoard",{}) },
    addDrawingInfo(data,role){ bridge("addDrawingInfo",{drawingInfo:data,role}) },
    sendData(byteArray) {
      if (this.imsDCStatus === 1) return this.dataChannel.send(byteArray)
    },
    str2ByteArray(str) { return new TextEncoder().encode(str) }
  }
}
