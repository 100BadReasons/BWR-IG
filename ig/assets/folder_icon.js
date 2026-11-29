// Sets or clears the "ready to review" Finder icon on post folders.
//   osascript -l JavaScript folder_icon.js set <logo.png> <folder>...
//   osascript -l JavaScript folder_icon.js clear <folder>...
//   osascript -l JavaScript folder_icon.js render <logo.png> <out.png>   (preview only)
// The icon is the normal macOS folder with a black band across its foot carrying the
// Logo Red (#962831) wordmark: Logo Red only ever sits on black (Color Library).
ObjC.import('AppKit');

function icon(logoPath) {
  var S = 1024;
  var ws = $.NSWorkspace.sharedWorkspace;
  var folder = ws.iconForFileType('public.folder');  // the plain system folder icon
  folder.size = $.NSMakeSize(S, S);
  var logo = $.NSImage.alloc.initWithContentsOfFile(logoPath);
  if (!logo || logo.isNil()) throw new Error('logo not found: ' + logoPath);

  var img = $.NSImage.alloc.initWithSize($.NSMakeSize(S, S));
  img.lockFocus;
  folder.drawInRectFromRectOperationFraction($.NSMakeRect(0, 0, S, S), $.NSZeroRect, $.NSCompositingOperationSourceOver, 1);
  // band: black pill near the bottom of the folder body
  var bw = 840, bh = 210, bx = (S - bw) / 2, by = 170;
  $.NSColor.blackColor.setFill;
  $.NSBezierPath.bezierPathWithRoundedRectXRadiusYRadius($.NSMakeRect(bx, by, bw, bh), 46, 46).fill;
  var lw = 700, lh = lw * logo.size.height / logo.size.width;
  logo.drawInRectFromRectOperationFraction($.NSMakeRect((S - lw) / 2, by + (bh - lh) / 2, lw, lh),
                                           $.NSZeroRect, $.NSCompositingOperationSourceOver, 1);
  img.unlockFocus;
  return img;
}

function run(argv) {
  var ws = $.NSWorkspace.sharedWorkspace, cmd = argv[0], failed = [];
  if (cmd === 'render') {
    var rep = $.NSBitmapImageRep.imageRepWithData(icon(argv[1]).TIFFRepresentation);
    rep.representationUsingTypeProperties($.NSBitmapImageFileTypePNG, $()).writeToFileAtomically(argv[2], true);
    return 'ok';
  }
  var img = cmd === 'set' ? icon(argv[1]) : $();
  var folders = argv.slice(cmd === 'set' ? 2 : 1);
  for (var i = 0; i < folders.length; i++) {
    if (!ws.setIconForFileOptions(img, folders[i], 0)) failed.push(folders[i]);
  }
  return failed.length ? 'failed:\n' + failed.join('\n') : 'ok';
}
