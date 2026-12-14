import AppKit
import CoreText
import Foundation

func fail(_ text:String)->Never { FileHandle.standardError.write(Data((text+"\n").utf8));exit(1) }
let fm=NSFontManager.shared
func fontList()->[[String:Any]] {
 var result=[[String:Any]]()
 for family in fm.availableFontFamilies.sorted() {
  for member in fm.availableMembers(ofFontFamily:family) ?? [] {
   guard let name=member[0] as? String,let face=member[1] as? String,let font=NSFont(name:name,size:20) else {continue}
   let traits=fm.traits(of:font)
   result.append(["id":name,"family":family,"face":face,"bold":traits.contains(.boldFontMask),"italic":traits.contains(.italicFontMask)])
  }
 }
 return result
}
func output(_ value:Any){let data=try! JSONSerialization.data(withJSONObject:value,options:[.sortedKeys]);FileHandle.standardOutput.write(data)}
if CommandLine.arguments.count==2 && CommandLine.arguments[1]=="fonts" {output(fontList());exit(0)}
guard CommandLine.arguments.count==3 else {fail("Provide caption JSON and output PNG")}
let input=try Data(contentsOf:URL(fileURLWithPath:CommandLine.arguments[1]))
guard let request=try JSONSerialization.jsonObject(with:input) as? [String:Any],let width=request["width"] as? Int,let height=request["height"] as? Int,width>0,height>0,width<=7680,height<=7680 else {fail("Invalid canvas")}
guard let bitmap=NSBitmapImageRep(bitmapDataPlanes:nil,pixelsWide:width,pixelsHigh:height,bitsPerSample:8,samplesPerPixel:4,hasAlpha:true,isPlanar:false,colorSpaceName:.deviceRGB,bytesPerRow:0,bitsPerPixel:0),let context=NSGraphicsContext(bitmapImageRep:bitmap) else {fail("Cannot create caption canvas")}
NSGraphicsContext.saveGraphicsState();NSGraphicsContext.current=context
context.cgContext.clear(CGRect(x:0,y:0,width:width,height:height))
func num(_ d:[String:Any],_ key:String,_ fallback:Double)->Double {return (d[key] as? NSNumber)?.doubleValue ?? fallback}
func color(_ value:Any?,_ alpha:Double=1)->NSColor {
 let hex=(value as? String ?? "#ffffff").trimmingCharacters(in:CharacterSet(charactersIn:"#"));let n=UInt32(hex,radix:16) ?? 0xffffff
 return NSColor(calibratedRed:CGFloat((n>>16)&255)/255,green:CGFloat((n>>8)&255)/255,blue:CGFloat(n&255)/255,alpha:CGFloat(alpha))
}
for item in request["items"] as? [[String:Any]] ?? [] {
 let s=item["style"] as? [String:Any] ?? [:],text=item["text"] as? String ?? ""
 NSGraphicsContext.saveGraphicsState()
 if let path=item["image"] as? String,let image=NSImage(contentsOfFile:path) {image.draw(in:NSRect(x:0,y:0,width:width,height:height));NSGraphicsContext.restoreGraphicsState();continue}
 if let group=item["group"] as? [String:Any] {
  let zoom=num(group,"zoom",1),cx=num(group,"x",0.5),cy=num(group,"y",0.5)
  context.cgContext.translateBy(x:CGFloat(Double(width)*(0.5-cx*zoom+num(group,"dx",0)/100)),y:CGFloat(Double(height)*(0.5-(1-cy)*zoom-num(group,"dy",0)/100)))
  context.cgContext.scaleBy(x:CGFloat(zoom),y:CGFloat(zoom))
 }
 context.cgContext.setAlpha(CGFloat(num(s,"opacity",1)))
 let size=CGFloat(num(s,"size",5)*Double(height)/100),fontName=s["font"] as? String ?? "Helvetica"
 guard let font=NSFont(name:fontName,size:size) else {fail("Selected font is no longer installed")}
 let paragraph=NSMutableParagraphStyle();paragraph.alignment=(s["align"] as? String)=="left" ? .left : (s["align"] as? String)=="right" ? .right : .center
 paragraph.lineSpacing=CGFloat(num(s,"line_spacing",0.15))*size
 paragraph.lineBreakMode = .byWordWrapping
 let attrs:[NSAttributedString.Key:Any]=[.kern:num(s,"kerning",0),.font:font,.foregroundColor:color(s["fill"]),.paragraphStyle:paragraph]
 let maxWidth=CGFloat(num(s,"width",85)*Double(width)/100)
 let attributed=NSAttributedString(string:text,attributes:attrs)
 let measured=attributed.boundingRect(with:NSSize(width:maxWidth,height:CGFloat(height)*0.9),options:[.usesLineFragmentOrigin,.usesFontLeading])
 let h=ceil(measured.height)+2,w=maxWidth
 let centerX=CGFloat(num(s,"x",50)*Double(width)/100),centerY=CGFloat((100-num(s,"y",85))*Double(height)/100)
 let x=max(0,min(CGFloat(width)-w,centerX-w/2)),y=max(0,min(CGFloat(height)-h,centerY-h/2))
 let rect=NSRect(x:x,y:y,width:w,height:h),pad=CGFloat(num(s,"padding",0.3))*size
 if num(s,"background_opacity",0)>0 {
  color(s["background"],num(s,"background_opacity",0)).setFill()
  let tightWidth=min(w,ceil(measured.width)+2*pad)
  let bgX=paragraph.alignment == .left ? x-pad : paragraph.alignment == .right ? x+w-tightWidth+pad : centerX-tightWidth/2
  NSBezierPath(roundedRect:NSRect(x:max(0,bgX),y:max(0,y-pad),width:tightWidth,height:h+2*pad),xRadius:pad*0.5,yRadius:pad*0.5).fill()
 }
 let shadow=NSShadow();shadow.shadowColor=color(s["shadow_color"],num(s,"shadow_opacity",0.6));shadow.shadowBlurRadius=CGFloat(num(s,"shadow_blur",0));shadow.shadowOffset=NSSize(width:num(s,"shadow_x",0),height:-num(s,"shadow_y",0))
 if num(s,"shadow_blur",0)>0 || num(s,"shadow_x",0) != 0 || num(s,"shadow_y",0) != 0 {NSGraphicsContext.saveGraphicsState();shadow.set();attributed.draw(with:rect,options:[.usesLineFragmentOrigin,.usesFontLeading]);NSGraphicsContext.restoreGraphicsState()}
 if num(s,"glow",0)>0 {let glow=NSShadow();glow.shadowColor=color(s["glow_color"],0.85);glow.shadowBlurRadius=CGFloat(num(s,"glow",0));glow.shadowOffset = .zero;NSGraphicsContext.saveGraphicsState();glow.set();attributed.draw(with:rect,options:[.usesLineFragmentOrigin,.usesFontLeading]);NSGraphicsContext.restoreGraphicsState()}
 if num(s,"stroke",0)>0 {var stroke=attrs;stroke[.strokeColor]=color(s["stroke_color"]);stroke[.strokeWidth]=num(s,"stroke",0)/Double(size)*100;NSAttributedString(string:text,attributes:stroke).draw(with:rect,options:[.usesLineFragmentOrigin,.usesFontLeading])}
 attributed.draw(with:rect,options:[.usesLineFragmentOrigin,.usesFontLeading])
 NSGraphicsContext.restoreGraphicsState()
}
context.flushGraphics();NSGraphicsContext.restoreGraphicsState()
guard let png=bitmap.representation(using:.png,properties:[:]) else {fail("Cannot encode caption PNG")}
try png.write(to:URL(fileURLWithPath:CommandLine.arguments[2]),options:.atomic)
