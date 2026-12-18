#!/usr/bin/env python3
"""OptiMouse: cursor accessibility settings for Omarchy/Hyprland."""
import contextlib, fcntl, hashlib, json, os, re, shutil, struct, subprocess, sys, time, tempfile, threading
# The Omarchy shell reloads a plugin whenever a file in its folder changes.
sys.dont_write_bytecode=True
from cursor_resizer import sized_theme, cursor_visible_height
from cursor_resizer import claim_theme, convert_cursors, is_complete, is_generated_theme
from pathlib import Path

HOME=Path.home()
CONFIG=HOME/'.config/optimouse'
SETTINGS=CONFIG/'settings.json'
ICONS=HOME/'.local/share/icons'
HYPR=HOME/'.config/hypr'
PERSIST=HOME/'.local/state/omarchy/toggles/hypr/zz-optimouse.lua'
PLUGIN_ID='io.github.robbieuk1.optimouse'
PLUGIN_DIR=Path(__file__).resolve().parent
HOOK=HOME/'.config/omarchy/hooks/theme-set.d/optimouse'
DESKTOP=HOME/'.local/share/applications'/(PLUGIN_ID+'.desktop')
SHELL_CONFIG=HOME/'.config/omarchy/shell.json'
BRIDGE_PID=HOME/'.local/state/optimouse/bridge.pid'
APPLY_LOCK=HOME/'.local/state/optimouse/apply.lock'
THEME_COLORS=HOME/'.local/state/omarchy/current/theme/colors.toml'
APP_VERSION='0.4.1'
APP_ICONS={'gilded':'Gilded','mint':'Mint','kinetic':'Kinetic'}
DEFAULT={'size':32,'color':'#71FACC','follow_theme':True,'style':'outline','shake':False,'shake_scale':2.2,'shake_max':160,'sensitivity':2.5,'bar_widget':True,
         'icon':'gilded','bar_app_icon':False}

# A line that each file OptiMouse writes outside its own folders contains. One
# without it belongs to someone else, and is neither overwritten nor deleted.
HOOK_MARKER='# OptiMouse theme-set hook: recolour the pointer when the Omarchy theme changes.'
DESKTOP_MARKER='StartupWMClass='+PLUGIN_ID
PERSIST_MARKER='-- OptiMouse cursor overrides; loaded by Omarchy toggles'

def is_ours(path,marker):
    """Whether OptiMouse wrote this file. It never makes links, so those aren't."""
    if path.is_symlink() or not path.is_file(): return False
    try:
        with open(path,'rb') as handle: return marker.encode() in handle.read(4096).splitlines()
    except OSError: return False

def is_available(path,marker):
    return not os.path.lexists(path) or is_ours(path,marker)

def replace_file(path,text,mode=0o644):
    """Write a whole file in one step. A link at path is replaced, not followed."""
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix='.optimouse-',dir=path.parent)
    try:
        with os.fdopen(fd,'w') as handle: handle.write(text)
        os.chmod(name,mode)
        os.replace(name,path)
    finally:
        if os.path.exists(name): os.unlink(name)

def run(args, **kwargs):
    return subprocess.run(args, capture_output=True, text=True, timeout=8, **kwargs)

def read_settings():
    try: return {**DEFAULT,**json.loads(SETTINGS.read_text())}
    except (OSError,ValueError): return DEFAULT.copy()

def write_settings(data):
    CONFIG.mkdir(parents=True, exist_ok=True)
    # Replace atomically so the Quickshell file watcher sees a complete JSON file.
    payload=json.dumps(data,indent=2)+'\n'
    fd,name=tempfile.mkstemp(prefix='.settings-',dir=CONFIG)
    try:
        with os.fdopen(fd,'w') as handle:
            handle.write(payload)
        os.replace(name,SETTINGS)
    finally:
        if os.path.exists(name): os.unlink(name)

def theme_accent():
    """The current Omarchy theme's accent as #RRGGBB, or None if unavailable."""
    value=''
    if shutil.which('omarchy-theme-color'):
        try: value=run(['omarchy-theme-color','accent']).stdout.strip()
        except (OSError,subprocess.TimeoutExpired): pass
    if not re.fullmatch(r'#[0-9A-Fa-f]{6}',value):
        try: found=re.search(r'^\s*accent\s*=\s*["\'](#[0-9A-Fa-f]{6})["\']',
                             THEME_COLORS.read_text(),re.M)
        except OSError: found=None
        if not found: return None
        value=found.group(1)
    return value.upper()

def active_color(data):
    """The colour actually drawn: the theme's accent, or the chosen one."""
    return (theme_accent() if data['follow_theme'] else None) or data['color']

def contrast_color(rgb):
    """Partner colour for a filled pointer; matches contrastColor in Service.qml."""
    r,g,b=rgb
    return (255,255,255) if r*0.2126+g*0.7152+b*0.0722<115 else (16,16,16)

def base_theme():
    for name in ('Adwaita','default','Bibata-Modern-Classic','breeze_cursors'):
        for root in (Path('/usr/share/icons'), ICONS, HOME/'.icons'):
            p=root/name/'cursors'
            if p.is_dir() and any(p.iterdir()): return p
    raise RuntimeError('No system XCursor theme found. Install adwaita-cursors.')

def outline_pixel(b,g,r,a,rgb):
    """Give the light outline the colour; the dark body and shadow stay."""
    tr,tg,tb=rgb
    lum=(r*299+g*587+b*114)//1000
    w=min(1,max(0,(lum-35))/220)
    return round(b*(1-w)+tb*w),round(g*(1-w)+tg*w),round(r*(1-w)+tr*w)

def filled_pixel(b,g,r,a,rgb):
    """Give the dark body the colour and the light outline a contrasting one.

    XCursor colours are premultiplied by alpha. Dark pixels that are not opaque
    are the drop shadow rather than the body, so they stay black.
    """
    light=min(1,(r*299+g*587+b*114)/1000/a)
    body=(1-light)*max(0,(a-200)/55)
    return tuple(min(a,round(a/255*(fill*body+edge*light)))
                 for fill,edge in reversed(list(zip(rgb,contrast_color(rgb)))))

# Plenty for real artwork, but photo-like images can't fill the memory.
MAX_PALETTE=65536

def tint_xcursor(raw, rgb, style='outline'):
    """Recolour a cursor while retaining shadows, antialiasing and animations."""
    recolour=filled_pixel if style=='filled' else outline_pixel
    data=bytearray(raw)
    if len(data)<16 or data[:4]!=b'Xcur': return raw
    _,_,n=struct.unpack_from('<III',data,4)
    if n>10000: return raw
    # Images that don't overlap can't hold more pixels than the file does, so
    # a file that lists one image many times is left alone.
    remaining=len(data)//4
    # Cursor artwork reuses a small palette of opaque/antialiased RGB values.
    # Cache each recolour once instead of recalculating luminance and mixing
    # three channels for every pixel in every animation frame.
    palette={}
    for i in range(n):
        off=16+i*12
        if off+12>len(data): break
        typ,_,pos=struct.unpack_from('<III',data,off)
        if typ!=0xfffd0002 or pos+36>len(data): continue
        header,chunk_typ,_,_,width,height,_,_,_=struct.unpack_from('<IIIIIIIII',data,pos)
        if chunk_typ!=typ or width*height>4_000_000: continue
        start=pos+header
        if header<36 or start+width*height*4>len(data): continue
        remaining-=width*height
        if remaining<0: return raw
        stop=start+width*height*4
        if sys.byteorder=='little':
            # On Omarchy's x86-64 machines, a 32-bit memoryview allows one
            # read and one write per pixel, instead of four Python byte
            # operations. Keep the alpha byte unchanged; this produces
            # byte-for-byte identical cursor images to the previous code.
            pixels=memoryview(data)[start:stop].cast('I')
            for index,value in enumerate(pixels):
                if not (value & 0xff000000):
                    continue
                tinted=palette.get(value)
                if tinted is None:
                    b,g,r=value & 255,(value >> 8) & 255,(value >> 16) & 255
                    b,g,r=recolour(b,g,r,value >> 24,rgb)
                    tinted=(value & 0xff000000) | b | (g << 8) | (r << 16)
                    if len(palette)<MAX_PALETTE: palette[value]=tinted
                pixels[index]=tinted
            pixels.release()
        else:
            # XCursor pixels are always little-endian BGRA, even when
            # Python runs on a big-endian system.
            for j in range(start,stop,4):
                if data[j+3]==0:
                    continue
                b,g,r=data[j],data[j+1],data[j+2]
                key=(b,g,r,data[j+3])
                tinted=palette.get(key)
                if tinted is None:
                    tinted=recolour(*key,rgb)
                    if len(palette)<MAX_PALETTE: palette[key]=tinted
                data[j],data[j+1],data[j+2]=tinted
    return bytes(data)

def source_signature(source):
    """Fingerprint file names, sizes, and mtimes without reading large cursors."""
    entries=[]
    for entry in source.iterdir():
        stat=entry.lstat()
        entries.append((entry.name,stat.st_size,stat.st_mtime_ns))
    payload=json.dumps(sorted(entries),separators=(',',':')).encode()
    return hashlib.sha256(payload).hexdigest()

def create_theme(color, style='outline'):
    source=base_theme()
    target=ICONS/('OptiMouse-'+color.lstrip('#').upper()
                  +('-Filled' if style=='filled' else ''))
    dst=target/'cursors'
    stamp=target/'.optimouse-cache.json'
    signature=source_signature(source)
    # A colour used before is safe to reuse if the source files haven't
    # changed and all of the expected theme entries are still present.
    try:
        meta=json.loads(stamp.read_text())
        if (meta.get('version')==1 and meta.get('source')==str(source)
                and meta.get('signature')==signature
                and dst.is_dir() and (target/'index.theme').is_file()
                and is_complete(source,dst,meta.get('skipped',()))):
            return target.name
    except (OSError,ValueError,TypeError,AttributeError):
        pass

    claim_theme(target,stamp,'[Icon Theme]\nName=OptiMouse Custom\nComment=Cursor palette generated by OptiMouse\nInherits=Adwaita\n')
    rgb=tuple(int(color[i:i+2],16) for i in (1,3,5))
    skipped=convert_cursors(source,dst,lambda raw: tint_xcursor(raw,rgb,style))
    stamp.write_text(json.dumps({'version':1,'source':str(source),'signature':signature,
                                 'skipped':skipped})+'\n')
    return target.name


_THEME_BUILD_LOCK=threading.Lock()

def prepare_custom_theme(color, style='outline'):
    """Build a custom colour without changing active desktop settings."""
    with _THEME_BUILD_LOCK:
        return create_theme(color,style)


def prepare_cursor_choice(data):
    """Generate the selected cursor size and colour, but never activate them.

    Size-specific raster themes are cached; using this during preparation
    allows Apply to load the already-built artwork straight away.
    """
    size=max(16,min(128,int(data['size'])))
    with _THEME_BUILD_LOCK:
        base=create_theme(active_color(data),data['style'])
        return sized_theme(base,size,ICONS,
                           (ICONS,HOME/'.icons',Path('/usr/share/icons')))



def current_theme():
    for k in ('HYPRCURSOR_THEME','XCURSOR_THEME'):
        v=os.environ.get(k)
        if v and v!='OptiMouse-Custom': return v
    try:
        r=run(['gsettings','get','org.gnome.desktop.interface','cursor-theme'])
        value=r.stdout.strip().strip("'\"")
        if value and value!='OptiMouse-Custom': return value
    except (OSError,subprocess.TimeoutExpired): pass
    return 'Adwaita'

def persist_cursor(theme,size):
    if not re.fullmatch(r'[A-Za-z0-9_.+-]{1,128}',theme):
        raise ValueError('Invalid cursor theme name')
    lines=[f'hl.env("HYPRCURSOR_THEME", "{theme}")',
           f'hl.env("XCURSOR_THEME", "{theme}")',
           f'hl.env("HYPRCURSOR_SIZE", "{size}")',
           f'hl.env("XCURSOR_SIZE", "{size}")']
    if not is_available(PERSIST,PERSIST_MARKER):
        raise RuntimeError(f'{PERSIST} was not made by OptiMouse. Move it and try again.')
    replace_file(PERSIST,'\n'.join([PERSIST_MARKER,*lines])+'\n')

def update_gtk_settings_ini(content,theme,size):
    """Update only GTK cursor keys, preserving unrelated settings and sections."""
    keys=('gtk-cursor-theme-name','gtk-cursor-theme-size')
    updates=('gtk-cursor-theme-name='+theme,'gtk-cursor-theme-size='+str(size))
    lines=content.splitlines()
    output=[]
    inside=False
    found=False
    inserted=False
    for line in lines:
        stripped=line.strip()
        if stripped.startswith('[') and stripped.endswith(']'):
            if inside and not inserted:
                output.extend(updates)
                inserted=True
            inside=stripped.lower()=='[settings]'
            if inside:
                found=True
                inserted=False
        if inside and any(stripped.startswith(key+'=') or
                          stripped.startswith(key+' =') for key in keys):
            continue
        output.append(line)
    if not found:
        if output and output[-1].strip():
            output.append('')
        output.append('[Settings]')
        output.extend(updates)
    elif inside and not inserted:
        output.extend(updates)
    return '\n'.join(output)+'\n'

def replace_gtk_settings(path,text):
    """Save a GTK settings.ini, keeping its permissions and any link to it.

    These are the user's own files, and dotfile managers often link them.
    """
    path=path.resolve()
    replace_file(path,text,path.stat().st_mode&0o777 if path.exists() else 0o644)

def sync_gtk_cursor_settings(theme,size):
    """Synchronise GTK3/GTK4 cursor settings without rewriting other options.

    Oma Cursor Style also writes both settings.ini files. OptiMouse retains
    its Omarchy toggle persistence rather than editing hyprland.lua itself.
    """
    for version in ('gtk-3.0','gtk-4.0'):
        path=HOME/'.config'/version/'settings.ini'
        original=path.read_text() if path.exists() else ''
        updated=update_gtk_settings_ini(original,theme,size)
        if updated==original:
            continue
        replace_gtk_settings(path,updated)

def checked(command,label):
    result=run(command)
    if result.returncode:
        raise RuntimeError(label+': '+(result.stderr.strip() or result.stdout.strip() or 'command failed'))
    return result

@contextlib.contextmanager
def apply_lock():
    """Serialise Apply with theme changes, which run in their own process."""
    APPLY_LOCK.parent.mkdir(parents=True,exist_ok=True)
    with open(APPLY_LOCK,'w') as handle:
        fcntl.flock(handle,fcntl.LOCK_EX)
        yield

def theme_changed():
    """Recolour the pointer after an Omarchy theme switch (theme-set hook).

    Settings and theme are read under the lock, so the last of several quick
    switches always wins. Does nothing until settings have been applied once.
    """
    with apply_lock():
        data=read_settings()
        if not data['follow_theme'] or not is_ours(PERSIST,PERSIST_MARKER): return
        # Already showing this colour, for example after re-applying a theme.
        if data.get('active_color')==active_color(data): return
        _apply(data)

def toggle_style():
    """Switch between filled and outlined (right-click on the bar widget)."""
    with apply_lock():
        data=read_settings()
        _apply({**data,'style':'outline' if data['style']=='filled' else 'filled'})

def place_widget():
    """Put the widget on the bar if it isn't there; an existing one stays put.

    Hiding needs no change to the bar: the widget hides itself, so it keeps
    its place for when it is shown again.
    """
    try: layout=json.loads(SHELL_CONFIG.read_text())['bar']['layout']
    except (OSError,ValueError,KeyError,TypeError): layout={}
    if any(isinstance(entry,dict) and entry.get('id')==PLUGIN_ID
           for section in layout.values() for entry in section): return
    checked(['omarchy','bar','put',PLUGIN_ID],'Top bar widget')

def icon_path(name):
    return PLUGIN_DIR/'icons'/((name if name in APP_ICONS else DEFAULT['icon'])+'.png')

def integrate(data):
    """Add the app launcher entry and the hook that follows theme changes.

    Returns the paths left alone because something else already uses them.
    """
    hook=(PLUGIN_DIR/'hooks/optimouse').read_text()
    launcher=f'''[Desktop Entry]
Type=Application
Name=OptiMouse
Comment=Pointer colour, size and shake to find for Omarchy
Exec="{PLUGIN_DIR/'optimouse.py'}"
Icon={icon_path(data['icon'])}
Terminal=false
Categories=Settings;Accessibility;
StartupNotify=true
StartupWMClass={PLUGIN_ID}
'''
    kept=[]
    for path,marker,text,mode in ((HOOK,HOOK_MARKER,hook,0o755),
                                  (DESKTOP,DESKTOP_MARKER,launcher,0o644)):
        if not is_available(path,marker): kept.append(path)
        elif not path.exists() or path.read_text()!=text: replace_file(path,text,mode)
    return kept

def kept_message(kept):
    return ''.join(f' Left {path} alone: OptiMouse did not create it.' for path in kept)

def uninstall():
    """Undo everything OptiMouse set up outside its plugin folder."""
    kept=[]
    for path,marker in ((HOOK,HOOK_MARKER),(DESKTOP,DESKTOP_MARKER),(PERSIST,PERSIST_MARKER)):
        if is_available(path,marker): path.unlink(missing_ok=True)
        else: kept.append(path)
    for path in (SETTINGS,APPLY_LOCK,APPLY_LOCK.with_name('theme-change.log')):
        path.unlink(missing_ok=True)
    for version in ('gtk-3.0','gtk-4.0'):
        path=HOME/'.config'/version/'settings.ini'
        content=path.read_text() if path.exists() else ''
        if 'gtk-cursor-theme-name=OptiMouse-' in content:
            replace_gtk_settings(path,''.join(line for line in content.splitlines(True)
                                              if not line.startswith('gtk-cursor-theme-')))
    for key in ('cursor-theme','cursor-size'):
        run(['gsettings','reset','org.gnome.desktop.interface',key])
    # Omarchy's own cursor size, from its Hyprland environment defaults.
    run(['hyprctl','setcursor','Adwaita','24'])
    for theme in ICONS.glob('OptiMouse-*'):
        if is_generated_theme(theme): shutil.rmtree(theme)
        else: kept.append(theme)
    for path in kept: print('Kept, because OptiMouse did not create it:',path)

def apply(data):
    """Apply cursor settings; return phase durations for troubleshooting."""
    with apply_lock():
        return _apply(data)

def _apply(data):
    phases={}
    checkpoint=time.monotonic()
    size=max(16,min(128,int(data['size'])))
    # Resolve the colour once: the shake overlay reads it from the settings.
    data={**data,'active_color':active_color(data)}
    theme,has_raster_size=prepare_cursor_choice(data)
    phases['theme']=time.monotonic()-checkpoint
    phases['resized']=float(has_raster_size)
    if not shutil.which('hyprctl'):
        raise RuntimeError('hyprctl is unavailable')
    checkpoint=time.monotonic()
    persist_cursor(theme,size)
    phases['save']=time.monotonic()-checkpoint
    checkpoint=time.monotonic()
    checked(['hyprctl','setcursor',theme,str(size)],'Cursor apply')
    phases['hyprland']=time.monotonic()-checkpoint
    checkpoint=time.monotonic()
    if shutil.which('gsettings'):
        checked(['gsettings','set','org.gnome.desktop.interface','cursor-theme',theme],'GTK cursor theme')
        checked(['gsettings','set','org.gnome.desktop.interface','cursor-size',str(size)],'GTK cursor size')
    sync_gtk_cursor_settings(theme,size)
    phases['gtk']=time.monotonic()-checkpoint
    checkpoint=time.monotonic()
    # Reuse the already proven Shake Preview path. Do not change the shake
    # service, move the mouse, or perform a compositor-wide reload.
    refreshed=overlay_running()
    if refreshed:
        write_settings({**data, 'preview_token':str(time.time_ns())})
    else:
        write_settings(data)
    phases['preview']=time.monotonic()-checkpoint
    return theme,refreshed,phases


def overlay_running():
    """Check that the Quickshell service actually started its cursor bridge."""
    try:
        pid=int(BRIDGE_PID.read_text().strip())
        if pid<=0:
            return False
        command=(Path('/proc')/str(pid)/'cmdline').read_bytes()
        return b'cursor-bridge.py' in command
    except (ValueError,OSError):
        return False

def diagnostics():
    print('OptiMouse',APP_VERSION,'diagnostics')
    for command in (['hyprctl','version'],['hyprctl','-j','cursorpos'],
                    ['gsettings','get','org.gnome.desktop.interface','cursor-theme'],
                    ['omarchy','plugin','list']):
        try:
            result=run(command)
            print(' '.join(command), 'exit',result.returncode)
            print(result.stdout[:900],result.stderr[:500])
        except Exception as error: print(str(error))
    print('Omarchy theme accent:',theme_accent())
    print('Plugin path:',PLUGIN_DIR)
    print('Theme hook:',HOOK,'exists:',HOOK.exists())
    print('Overlay bridge active:',overlay_running())
    print('Toggle path:',PERSIST,'exists:',PERSIST.exists())


def mix(rgb,other,amount):
    """Blend amount (0-1) of rgb into other."""
    return tuple(round(o+(c-o)*amount) for c,o in zip(rgb,other))

def app_css(accent):
    """The settings window's colours: shades of the theme accent on black."""
    black,white=(0,0,0),(255,255,255)
    rgb=tuple(int((accent or '#6EF4C0')[i:i+2],16) for i in (1,3,5))
    # Light themes can have a dark accent, which would vanish on black.
    while contrast_color(rgb)==white: rgb=mix(rgb,white,0.85)
    shades={'accent':rgb,'on_accent':contrast_color(rgb),
            'text':mix(rgb,white,0.12),'hint':mix(mix(rgb,white,0.25),black,0.72),
            'card':mix(rgb,black,0.09),'card_border':mix(rgb,black,0.27),
            'button':mix(rgb,black,0.17),'button_border':mix(rgb,black,0.36)}
    css=CSS
    for name,value in shades.items():
        css=css.replace('@'+name+'@','#%02X%02X%02X'%value)
    return css

CSS='''
window { background: #000000; color: @text@; }
scrolledwindow, viewport { background: transparent; }
headerbar { background: #000000; border-bottom: 1px solid @card_border@; }
label { color: @text@; }
button { background: @button@; color: @text@; border: 1px solid @button_border@; border-radius: 10px; padding: 10px; }
button.suggested-action { background: @accent@; }
button.suggested-action label { color: @on_accent@; font-weight: 700; }
scale highlight { background: @accent@; }
check:checked, radio:checked { background: @accent@; border-color: @accent@; color: @on_accent@; }
.card { background: @card@; padding: 18px; border: 1px solid @card_border@; border-radius: 12px; }
.heading { font-size: 18px; font-weight: 700; color: @accent@; }
.hint { color: @hint@; }
'''

def gui():
    import gi
    gi.require_version('Gtk','3.0')
    gi.require_version('GdkPixbuf','2.0')
    from gi.repository import Gtk,Gdk,GdkPixbuf,GLib
    # The window's app id, which ties it to the launcher entry and its icon.
    GLib.set_prgname(PLUGIN_ID)
    import threading

    initial=read_settings()
    win=Gtk.Window(title='OptiMouse '+APP_VERSION)
    win.set_default_size(640,900)
    win.set_border_width(18)
    win.connect('destroy',Gtk.main_quit)
    provider=Gtk.CssProvider()
    provider.load_from_data(app_css(theme_accent()).encode())
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),provider,
                                             Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    outer=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12)
    win.add(outer)
    # Scrolls when the window is tiled shorter than the settings are.
    scroller=Gtk.ScrolledWindow()
    scroller.set_policy(Gtk.PolicyType.NEVER,Gtk.PolicyType.AUTOMATIC)
    outer.pack_start(scroller,True,True,0)
    root=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=12)
    scroller.add(root)

    def label(value,style=None):
        item=Gtk.Label(label=value,xalign=0)
        if style: item.get_style_context().add_class(style)
        return item

    def icon_image(name,size):
        scale=win.get_scale_factor()
        pixels=GdkPixbuf.Pixbuf.new_from_file_at_size(str(icon_path(name)),size*scale,size*scale)
        return Gtk.Image.new_from_surface(Gdk.cairo_surface_create_from_pixbuf(pixels,scale,None))

    root.pack_start(label('OptiMouse  •  Pointer accessibility   v'+APP_VERSION,'heading'),False,False,2)
    normal=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=10)
    normal.get_style_context().add_class('card')
    root.pack_start(normal,False,False,0)
    normal.pack_start(label('Normal pointer size','heading'),False,False,0)
    size=Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL,16,128,4)
    size.set_digits(0);size.set_value(initial['size'])
    size.set_value_pos(Gtk.PositionType.RIGHT)
    normal.pack_start(size,False,False,0)
    follow=Gtk.CheckButton(label='Follow Omarchy theme colour')
    follow.set_active(initial['follow_theme'])
    normal.pack_start(follow,False,False,0)
    style_row=Gtk.Box(spacing=12)
    style_row.pack_start(label('Pointer style'),False,False,0)
    filled=Gtk.RadioButton.new_with_label(None,'Filled')
    outlined=Gtk.RadioButton.new_with_label_from_widget(filled,'Outlined')
    (filled if initial['style']=='filled' else outlined).set_active(True)
    style_row.pack_start(filled,False,False,0)
    style_row.pack_start(outlined,False,False,0)
    normal.pack_start(style_row,False,False,0)
    color_row=Gtk.Box(spacing=12)
    # Gtk.ColorButton creates its own popup, which has been positioned at the
    # desktop's top-left on this Hyprland setup. Use a regular button and an
    # explicitly parented, modal chooser dialog instead.
    colour_state={'rgba':Gdk.RGBA(),'accent':theme_accent()}
    colour_state['rgba'].parse(initial['color'])
    chooser=Gtk.Button()
    chooser.set_tooltip_text('Choose pointer colour')
    chooser_contents=Gtk.Box(spacing=8)
    swatch=Gtk.DrawingArea()
    swatch.set_size_request(54,28)
    chooser_contents.pack_start(swatch,False,False,0)
    chooser_contents.pack_start(Gtk.Label(label='Choose…'),False,False,0)
    chooser.add(chooser_contents)

    def draw_swatch(widget,cr):
        allocation=widget.get_allocation()
        cr.set_source_rgb(0.2,0.2,0.2)
        cr.rectangle(0,0,allocation.width,allocation.height)
        cr.fill()
        shown=colour_state['rgba']
        if follow.get_active() and colour_state['accent']:
            shown=Gdk.RGBA()
            shown.parse(colour_state['accent'])
        Gdk.cairo_set_source_rgba(cr,shown)
        cr.rectangle(2,2,max(0,allocation.width-4),max(0,allocation.height-4))
        cr.fill()
        return False

    swatch.connect('draw',draw_swatch)

    def choose_colour(*_):
        dialog=Gtk.ColorChooserDialog(title='Choose pointer colour')
        dialog.set_transient_for(win)
        dialog.set_modal(True)
        dialog.set_destroy_with_parent(True)
        dialog.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
        dialog.set_use_alpha(False)
        dialog.set_rgba(colour_state['rgba'])
        try:
            if dialog.run()==Gtk.ResponseType.OK:
                colour_state['rgba']=dialog.get_rgba()
                swatch.queue_draw()
                queue_colour_preload()
        finally:
            dialog.destroy()

    chooser.connect('clicked',choose_colour)
    color_row.pack_start(chooser,False,False,0)
    color_row.pack_start(label('Pointer colour'),True,True,0)
    normal.pack_start(color_row,False,False,0)
    color_hint=label('', 'hint')
    normal.pack_start(color_hint,False,False,0)
    def sync_color(*_):
        following=follow.get_active()
        accent=colour_state['accent']
        chooser.set_sensitive(not following)
        swatch.queue_draw()
        color_hint.set_text(
            'Using your chosen colour for the normal and shake pointers.' if not following
            else 'Using the Omarchy theme accent, '+accent+'. It updates when the theme changes.'
            if accent else 'Omarchy theme colour not found; using your chosen colour.')
    follow.connect('toggled',sync_color)
    sync_color()
    preparation=label('Cursor artwork: not prepared', 'hint')
    preparation.set_line_wrap(True)
    normal.pack_start(preparation,False,False,0)
    preloader={'request':0,'timer':None}

    def staged_colour():
        c=colour_state['rgba']
        return '#%02X%02X%02X'%(round(c.red*255),round(c.green*255),round(c.blue*255))

    def staged_style():
        return 'filled' if filled.get_active() else 'outline'

    def queue_colour_preload(*_):
        # Debounce the size slider while dragging; the most recent request
        # wins. Preparation builds files but never calls hyprctl or gsettings.
        preloader['request']+=1
        request=preloader['request']
        if preloader['timer'] is not None:
            GLib.source_remove(preloader['timer'])
            preloader['timer']=None
        options={'size':int(size.get_value()),
                 'follow_theme':bool(follow.get_active()),
                 'style':staged_style(),
                 'color':staged_colour()}
        preparation.set_text('Preparing '+str(options['size'])+' px cursor artwork…')

        def begin():
            preloader['timer']=None

            def worker():
                try:
                    _theme,has_size=prepare_cursor_choice(options)
                    if has_size:
                        drawn=cursor_visible_height(_theme,options['size'],ICONS)
                        detail=('arrow artwork about '+str(drawn)+' px high'
                                if drawn is not None else 'image dimensions unavailable')
                        message=('Ready: '+str(options['size'])+' px target; '+detail+
                                 ' at 100% display scale. Press Apply.')
                    else:
                        message='Theme has no XCursor artwork; native resizing may remain limited.'
                except Exception as error:
                    message='Preparation failed: '+str(error)

                def finish():
                    if request==preloader['request']:
                        preparation.set_text(message)
                    return False

                GLib.idle_add(finish)

            threading.Thread(target=worker,daemon=True).start()
            return False

        preloader['timer']=GLib.timeout_add(180,begin)

    follow.connect('toggled',queue_colour_preload)
    size.connect('value-changed',queue_colour_preload)
    # One of the two radio buttons toggles on whenever the other goes off.
    filled.connect('toggled',queue_colour_preload)

    saved={'style':initial['style']}

    def refresh_style():
        # The bar widget can switch the style while this window is open.
        style=read_settings()['style']
        if style!=saved['style']:
            saved['style']=style
            (filled if style=='filled' else outlined).set_active(True)
        return True

    GLib.timeout_add_seconds(1,refresh_style)

    def refresh_accent():
        # Keep the swatch right when the theme changes while this is open.
        accent=theme_accent()
        if accent!=colour_state['accent']:
            colour_state['accent']=accent
            provider.load_from_data(app_css(accent).encode())
            sync_color()
            if follow.get_active(): queue_colour_preload()
        return True

    GLib.timeout_add_seconds(3,refresh_accent)

    program=Path(__file__).resolve()
    started_version=program.stat().st_mtime_ns

    def restart_if_updated():
        # A window left open across an update would apply settings the old way
        # and undo the new version's. Wait for the files to settle first.
        try: modified=program.stat().st_mtime_ns
        except OSError: return True
        if modified!=started_version and time.time_ns()-program.stat().st_ctime_ns>3e9:
            os.execv(sys.executable,[sys.executable,str(program)])
        return True

    GLib.timeout_add_seconds(2,restart_if_updated)

    shake_card=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=10)
    shake_card.get_style_context().add_class('card')
    root.pack_start(shake_card,False,False,0)
    shake=Gtk.CheckButton(label='Shake to find — temporarily enlarge pointer')
    shake.set_active(initial.get('shake',False))
    shake_card.pack_start(shake,False,False,0)
    shake_card.pack_start(label('Maximum shake pointer size','heading'),False,False,0)
    shake_max=Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL,32,256,8)
    shake_max.set_digits(0);shake_max.set_value(initial.get('shake_max',160))
    shake_max.set_value_pos(Gtk.PositionType.RIGHT)
    shake_card.pack_start(shake_max,False,False,0)
    sensitivity_row=Gtk.Box(spacing=12)
    sensitivity_row.pack_start(label('Shake sensitivity'),True,True,0)
    sensitivity=Gtk.ComboBoxText()
    for text in ('Light','Medium','Hard'): sensitivity.append_text(text)
    levels=[2.0,2.5,3.5]
    nearest=min(range(len(levels)),key=lambda i:abs(levels[i]-float(initial.get('sensitivity',2.5))))
    sensitivity.set_active(nearest)
    sensitivity_row.pack_end(sensitivity,False,False,0)
    shake_card.pack_start(sensitivity_row,False,False,0)
    preview=Gtk.Button(label='Preview enlarged pointer')
    shake_card.pack_start(preview,False,False,0)

    bar_card=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=10)
    bar_card.get_style_context().add_class('card')
    root.pack_start(bar_card,False,False,0)
    bar_widget=Gtk.CheckButton(label='Show OptiMouse in the top bar')
    bar_widget.set_active(initial['bar_widget'])
    bar_card.pack_start(bar_widget,False,False,0)
    bar_app_icon=Gtk.CheckButton(label='Use the app icon there, instead of the pointer symbol')
    bar_app_icon.set_active(initial['bar_app_icon'])
    bar_card.pack_start(bar_app_icon,False,False,0)
    bar_widget.connect('toggled',lambda *_: bar_app_icon.set_sensitive(bar_widget.get_active()))
    bar_app_icon.set_sensitive(initial['bar_widget'])
    bar_card.pack_start(label('App icon','heading'),False,False,0)
    icon_row=Gtk.Box(spacing=18)
    bar_card.pack_start(icon_row,False,False,0)
    icon_buttons={}
    for name,title in APP_ICONS.items():
        button=Gtk.RadioButton.new_from_widget(next(iter(icon_buttons.values()),None))
        contents=Gtk.Box(spacing=6)
        contents.pack_start(icon_image(name,52),False,False,0)
        contents.pack_start(Gtk.Label(label=title),False,False,0)
        button.add(contents)
        icon_buttons[name]=button
        icon_row.pack_start(button,False,False,0)
    icon_buttons.get(initial['icon'],icon_buttons[DEFAULT['icon']]).set_active(True)

    status=label('Ready. Use Apply settings to save cursor preferences.','hint')
    status.set_line_wrap(True)
    # Prevent long GTK labels from asking for a window wider than the screen.
    status.set_max_width_chars(66)
    root.pack_start(status,False,False,0)
    row=Gtk.Box(spacing=10)
    outer.pack_end(row,False,False,0)
    reset=Gtk.Button(label='Restore defaults')
    row.pack_start(reset,False,False,0)
    apply_btn=Gtk.Button(label='Apply settings')
    apply_btn.get_style_context().add_class('suggested-action')
    row.pack_end(apply_btn,False,False,0)
    # Keep total and component timings visible in the settings window.
    timing=label('Apply time: —','heading')
    row.pack_end(timing,False,False,12)
    breakdown=label('Timing: not measured yet', 'hint')
    breakdown.set_line_wrap(True)
    breakdown.set_max_width_chars(80)
    root.pack_start(breakdown,False,False,0)

    def collect():
        return {**read_settings(),'size':int(size.get_value()),'color':staged_colour(),
                'follow_theme':follow.get_active(),'style':staged_style(),'shake':shake.get_active(),
                'shake_max':int(shake_max.get_value()),
                'bar_widget':bar_widget.get_active(),
                'bar_app_icon':bar_app_icon.get_active(),
                'icon':next(name for name,button in icon_buttons.items() if button.get_active()),
                'sensitivity':levels[max(0,sensitivity.get_active())]}

    def apply_clicked(*_):
        options=collect()
        started=time.monotonic()
        apply_btn.set_sensitive(False)
        apply_btn.set_label('Applying…')
        timing.set_text('Apply time: measuring…')
        status.set_text('Applying cursor settings…')

        def finish(message,seconds,phases):
            apply_btn.set_label('Apply settings')
            apply_btn.set_sensitive(True)
            timing.set_text(f'Apply time: {seconds:.2f} s')
            status.set_text(message)
            if phases:
                breakdown.set_text(
                    'Theme {:.2f}s  •  Save {:.2f}s  •  Hyprland {:.2f}s  •  GTK {:.2f}s  •  Preview {:.2f}s'.format(
                        *(phases.get(key,0.0) for key in
                          ('theme','save','hyprland','gtk','preview'))))
            else:
                breakdown.set_text('Phase timings unavailable — see error above.')
            return False

        def worker():
            phases={}
            try:
                theme,refreshed,phases=apply(options)
                kept=integrate(options)
                if options['bar_widget']: place_widget()
                message=f'Applied {options["size"]} px nominal cursor setting.'
                if phases.get('resized'):
                    drawn=cursor_visible_height(theme,options['size'],ICONS)
                    if drawn is not None:
                        message+=f' Arrow artwork approximately {drawn} px high at 100% scale.'
                else:
                    message+=' Current theme could not provide native sized artwork.'
                if refreshed:
                    message+=' Pointer refresh requested.'
                else:
                    message+=' Overlay unavailable for refresh.'
                if not overlay_running():
                    message+=' Shake overlay not running.'
                message+=kept_message(kept)
            except Exception as error:
                message='Unable to apply: '+str(error)
            GLib.idle_add(finish,message,time.monotonic()-started,phases)

        threading.Thread(target=worker,daemon=True).start()

    def preview_clicked(*_):
        if not overlay_running():
            status.set_text('Shake overlay is not running. Run: omarchy plugin enable '+PLUGIN_ID)
            return
        options=collect()
        options['active_color']=active_color(options)
        # Previewing the pointer shouldn't change the bar widget or app icon.
        saved_now=read_settings()
        options.update({key:saved_now[key] for key in ('bar_widget','bar_app_icon','icon')})
        options['preview_token']=str(time.time_ns())
        try:
            write_settings(options)
            status.set_text('Preview requested — watch the pointer for the grow-and-shrink animation.')
        except Exception as error:
            status.set_text('Preview failed: '+str(error))

    def reset_clicked(*_):
        size.set_value(DEFAULT['size'])
        follow.set_active(DEFAULT['follow_theme'])
        outlined.set_active(True)
        bar_widget.set_active(DEFAULT['bar_widget'])
        bar_app_icon.set_active(DEFAULT['bar_app_icon'])
        icon_buttons[DEFAULT['icon']].set_active(True)
        shake.set_active(DEFAULT['shake'])
        shake_max.set_value(DEFAULT['shake_max'])
        sensitivity.set_active(1)
        colour_state['rgba'].parse(DEFAULT['color'])
        swatch.queue_draw()
        queue_colour_preload()
        status.set_text('Defaults selected. Press Apply settings to save.')

    apply_btn.connect('clicked',apply_clicked)
    preview.connect('clicked',preview_clicked)
    reset.connect('clicked',reset_clicked)
    win.show_all()
    # Warm the existing custom selection without changing the live pointer.
    queue_colour_preload()
    Gtk.main()

if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='--version': print('OptiMouse',APP_VERSION)
    elif len(sys.argv)>1 and sys.argv[1]=='--diagnose': diagnostics()
    elif len(sys.argv)>1 and sys.argv[1]=='--apply':
        print('Applied cursor theme:',apply(read_settings()))
        print(kept_message(integrate(read_settings())).strip() or 'Launcher and theme hook are in place.')
    elif len(sys.argv)>1 and sys.argv[1]=='--uninstall': uninstall()
    elif len(sys.argv)>1 and sys.argv[1]=='--theme-changed': theme_changed()
    elif len(sys.argv)>1 and sys.argv[1]=='--toggle-style': toggle_style()
    else: gui()
