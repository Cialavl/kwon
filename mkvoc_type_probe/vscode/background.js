'use strict';
const vscode=require('vscode');
const {Playlist,limitMiB}=require('./backgroundImages');

const config=()=>vscode.workspace.getConfiguration('kwon.background');
const update=(key,value)=>config().update(key,value,vscode.ConfigurationTarget.Global);
const rule='.monaco-workbench:is(&,.monaco-workbench)';
// Use the pane's positioned wrapper. The pane itself may already use both
// pseudo-elements for its borders. Include the grids behind floating panes
// so their gaps get the same tint throughout the transition.
const pane=selector=>'.split-view-view:has(> .part'+selector+')';
const surface=all=>all?':is(.monaco-grid-view,'+pane('')+')':'.part.editor .editor-container';

function picture(image,options) {
    const fit=options.fit==='contain'?'contain':'cover';
    // Keep var() out of the image declaration. In the desktop renderer,
    // variable substitution invalidates it near 2 MiB of base64 text.
    // The inset tint paints above the image and below the pane's contents.
    return 'background-color:var(--kwon-base,var(--vscode-editor-background))!important;'+
        'background-image:url("'+image.uri+'")!important;'+
        'box-shadow:inset 0 0 0 110vmax var(--kwon-shade)!important;'+
        'background-size:'+fit+'!important;'+
        'background-attachment:'+(options.scope==='workbench'?'fixed':'scroll')+'!important;'+
        'background-repeat:no-repeat!important;background-position:center!important;';
}

// Keep scrolling markers and the drag hit area. The canvas is painted by
// Monaco, separately from the CSS track. Blend just that canvas on themes
// where its backing color would otherwise leave a solid vertical stripe.
function navigationSurfaces(css,all) {
    const host=rule+':is(.vs,.vs-dark) ';
    const pane=all?'.part:is(.editor,.panel,.sidebar,.auxiliarybar)':'.part.editor .editor-container';
    const editor=pane+' .monaco-editor:not(.monaco-editor .monaco-editor)';
    const track=host+pane+' .monaco-scrollable-element > .scrollbar';
    const accent='var(--vscode-focusBorder,var(--vscode-textLink-foreground))';
    css.push(track+' {background-color:transparent!important;}',
        track+' > .slider {border-radius:8px!important;background-color:color-mix(in srgb,var(--vscode-scrollbarSlider-background) 68%,transparent)!important;}',
        track+' > .slider:hover {background-color:var(--vscode-scrollbarSlider-hoverBackground)!important;}',
        track+' > .slider.active {background-color:var(--vscode-scrollbarSlider-activeBackground)!important;}',
        rule+'.vs-dark '+editor+' .decorationsOverviewRuler {mix-blend-mode:lighten;}',
        rule+'.vs '+editor+' .decorationsOverviewRuler {mix-blend-mode:darken;}');
    if (all) {
        const crumb=host+'.part.editor .breadcrumbs-control';
        // The tree pins a second copy of the ancestor rows over the list.
        // Blur once behind the group so scrolling labels stay out of view.
        const tree=host+'.part:is(.sidebar,.auxiliarybar) .explorer-folders-view .monaco-tree-sticky-container:not(.empty)';
        const row=tree+' .monaco-tree-sticky-row.monaco-list-row';
        const panel=host+'.part.panel > .title';
        const field=panel+' .viewpane-filter .monaco-inputbox:not(.error,.warning,.info)';
        const select=panel+' .select-container .monaco-select-box';
        const control=(selector,token)=>css.push(
            selector+' {--kwon-control:var(--vscode-'+token+'-background,var(--vscode-panel-background));'+
                'background-color:color-mix(in srgb,var(--kwon-control) 60%,transparent)!important;'+
                'box-shadow:inset 0 0 0 1px color-mix(in srgb,currentColor 18%,transparent);'+
                'backdrop-filter:blur(10px);}',
            selector+':hover {background-color:color-mix(in srgb,var(--kwon-control) 76%,transparent)!important;}',
            selector+':focus-within {background-color:color-mix(in srgb,var(--kwon-control) 89%,transparent)!important;'+
                'box-shadow:inset 0 0 0 1px '+accent+';}');
        css.push(tree+' {background-color:color-mix(in srgb,var(--vscode-sideBar-background) 68%,transparent)!important;'+
                'backdrop-filter:blur(14px) saturate(115%);'+
                'box-shadow:inset 0 -1px color-mix(in srgb,'+accent+' 28%,transparent),0 4px 9px -6px rgb(0 0 0 / 35%);}',
            row+':not(.focused,.selected,:hover,.drop-target,.highlighted) {background-color:transparent!important;}');
        control(field,'input');
        control(select,'dropdown');
        // Native options may inherit the closed selector's translucent fill.
        css.push(select+' option {background-color:var(--vscode-dropdown-listBackground,var(--vscode-dropdown-background));}');
        css.push(rule+':is(.vs,.vs-dark) .monaco-sash:not(.hover):not(.active) {background-color:transparent!important;}',
            crumb+', '+crumb+' .monaco-breadcrumbs {background-color:transparent!important;}',
            crumb+' .monaco-breadcrumb-item:last-child:not(.focused):not(.selected) {'+
                'background-color:color-mix(in srgb,'+accent+' 11%,transparent);border-radius:4px;}');
    }
    // Give the pinned ancestors one frosted backing. Per-line opacity would
    // also fade glyphs, folding controls and indicators. Keep peek native.
    const sticky=host+editor+' .sticky-widget:not(.peek)';
    css.push(sticky+' {'+
        '--kwon-pin:'+accent+';'+
        'background-color:color-mix(in srgb,var(--vscode-editor-background) 65%,transparent)!important;'+
        'backdrop-filter:blur(14px) saturate(115%);'+
        'border-bottom-color:color-mix(in srgb,var(--kwon-pin) 36%,transparent)!important;'+
        'box-shadow:0 4px 9px -6px rgb(0 0 0 / 35%)!important;}',
        sticky+' :is(.sticky-widget-line-numbers,.sticky-widget-lines-scrollable,.sticky-widget-lines,.sticky-line-number,.sticky-line-content) '+
            '{background-color:transparent!important;}',
        sticky+' .sticky-line-number {box-shadow:inset 2px 0 color-mix(in srgb,var(--kwon-pin) 40%,transparent);}',
        sticky+' .sticky-line-number:last-child {color:var(--vscode-editorLineNumber-activeForeground)!important;box-shadow:inset 3px 0 var(--kwon-pin);}',
        sticky+' .sticky-line-content:last-child {background-image:linear-gradient(90deg,color-mix(in srgb,var(--kwon-pin) 14%,transparent),transparent 76%);}',
        sticky+' .sticky-line-content:hover {background-color:color-mix(in srgb,var(--vscode-editorStickyScrollHover-background,var(--kwon-pin)) 58%,transparent)!important;}');
}

// Desktop VS Code emits a stylesheet for the lifetime of a decoration type.
// No document ranges, editor listeners, DOM access or installation edits.
// CSS nesting keeps the styles owned by the disposable decoration rule.
// The selectors below are private Monaco details. Keep them in one place.
function decoration(image,options) {
    const all=options.scope==='workbench';
    const opacity=options.opacity/100;
    const css=[
        'transparent;',
        rule+' '+surface(all)+' {',
        '--kwon-image-opacity:'+opacity+';',
        '--kwon-shade:color-mix(in srgb,var(--kwon-base,var(--vscode-editor-background)) '+(100-options.opacity)+'%,transparent);',
        picture(image,options)+'}'
    ];
    const tint=(selector,token)=>css.push(rule+' '+pane(selector)+' {--kwon-base:var(--vscode-'+token+',var(--vscode-editor-background));}');
    const clear=(scope,selectors)=>css.push(rule+' '+scope+' :is('+selectors.join(',')+') {background-color:transparent!important;}');
    if (all) {
        css.push(rule+' '+pane('')+' > .part {background-color:transparent!important;}');
        tint(':is(.sidebar,.auxiliarybar)','sideBar-background');
        tint('.activitybar','activityBar-background');
        tint('.panel','panel-background');
        tint('.titlebar','titleBar-activeBackground');
        tint('.statusbar','statusBar-background');
        // Modern tabs paint an opaque gradient even with a transparent color.
        // Target the strip only. Keep tab indicators, hover states and inputs.
        css.push(rule+' :is(.part.pane-composite-part > :is(.title.has-composite-bar,.header-or-footer),'+
            '.part.editor .editor-group-container > .title) {'+
            'background-image:none!important; background-color:transparent!important;}');
        clear('.part:is(.sidebar,.auxiliarybar,.panel)',[
            '.composite.title','.content','.pane','.pane-header','.monaco-list-rows',
            '.monaco-pane-view','.pane-body','.terminal-wrapper','.terminal-outer-container',
            '.terminal.xterm','.xterm-viewport','.xterm-scrollable-element'
        ]);
        clear('.part.editor',[
            '.editor-group-container','.editor-group-container > .title','.tabs-and-actions-container',
            '.tabs-container','.tab-fill','.monaco-breadcrumbs','.editor-container',
            '.editor-group-container > .editor-group-watermark','.empty-editor-hint',
            '.settings-editor','.settings-tree-container','.settings-toc-container',
            '.gettingStartedContainer','.gettingStartedSlide'
        ]);
        css.push(rule+' .part.editor > .content {background-color:transparent!important;}',
            rule+' .part.editor .tab:not(.active):not(:hover) {background-color:transparent!important;}',
            rule+' .part.editor .tab.active {background-color:color-mix(in srgb,var(--vscode-tab-activeBackground) 55%,transparent)!important;}');
        // xterm's accelerated renderer bakes its own solid background into a
        // canvas. Blend the containing layer, not its foreground or cursor.
        css.push(rule+'.vs-dark .part.panel > .content:has(.xterm-screen canvas) {mix-blend-mode:lighten;}',
            rule+'.vs .part.panel > .content:has(.xterm-screen canvas) {mix-blend-mode:darken;}');
    }
    const scope=all ? '.part:is(.editor,.panel,.sidebar,.auxiliarybar)' : '.part.editor .editor-container';
    clear(scope,[
        '.monaco-editor:not(.monaco-editor .monaco-editor)',
        '.monaco-editor > .overflow-guard > .margin',
        '.monaco-editor > .overflow-guard > .editor-scrollable > .lines-content',
        '.monaco-editor > .overflow-guard > .minimap'
    ]);
    // Monaco paints the minimap on an opaque canvas. Keep its ink and blend
    // only the minimap with the page. High-contrast themes keep native ink.
    css.push(rule+'.vs-dark '+scope+' .minimap {mix-blend-mode:lighten;}',
        rule+'.vs '+scope+' .minimap {mix-blend-mode:darken;}');
    navigationSurfaces(css,all);
    // Only verified raster bytes, a bounded number and enum literals enter CSS.
    return vscode.window.createTextEditorDecorationType({backgroundColor:css.join(' ')});
}

// Size each image independently. Only the outgoing picture changes opacity.
function outgoing(image,options,pseudo) {
    const all=options.scope==='workbench';
    const host=rule+' '+surface(all);
    const css=[
        'transparent;',
        host+' {isolation:isolate;'+(all?'':'position:relative;')+'}',
        host+pseudo+' {content:"";position:absolute;inset:0;pointer-events:none;z-index:-1;',
        picture(image,options),
        'opacity:0; transition:opacity '+options.transitionMs+'ms ease-in-out;',
        '@starting-style {opacity:1;}}'
    ];
    return vscode.window.createTextEditorDecorationType({backgroundColor:css.join(' ')});
}

function settings() {
    const cfg=config();
    const get=key=>cfg.inspect(key)?.globalValue ?? cfg.inspect(key)?.defaultValue;
    const number=(key,fallback,max)=>{
        const value=get(key);
        return Number.isFinite(value)?Math.min(max,Math.max(0,value)):fallback;
    };
    const seconds=Math.floor(number('intervalSeconds',300,86400));
    const folder=get('folder');
    return {
        enabled:get('enabled')===true,
        folder:typeof folder==='string'?folder.trim():'',
        opacity:number('opacity',12,100),
        interval:seconds===0 ? 0 : Math.max(5,seconds)*1000,
        transitionMs:Math.round(number('transitionMs',800,3000)),
        shuffle:get('order')==='shuffle',fit:get('fit'),
        scope:get('scope')==='editor'?'editor':'workbench'
    };
}

function register(context) {
    let timer,layer,current,warning,options,applied,playlist=new Playlist();
    let fading,finish,pseudo='::before';
    function stopFade() {
        clearTimeout(finish);
        fading?.dispose();
        fading=undefined;
    }
    let revision=0,disposed=false,queue=Promise.resolve();
    function clear() {
        clearTimeout(timer);
        stopFade();
        layer?.dispose();
        layer=current=undefined;
        playlist=new Playlist();
    }
    function warn(message) {
        if (message!==warning) vscode.window.showWarningMessage(message);
        warning=message;
    }
    function request(advance=false) {
        clearTimeout(timer);
        const rev=++revision;
        const previous=options;
        const next=settings();
        options=next;
        const stale=()=>rev!==revision || disposed;
        if (disposed || !next.enabled || !next.opacity || !next.folder) {
            clear();
            if (!disposed && next.enabled && !next.folder)
                warn('Kwon 背景需要本地图片。按 F1 执行“选择图片文件夹”。');
            else warning=undefined;
            return Promise.resolve();
        }
        if (previous?.folder!==next.folder || previous?.shuffle!==next.shuffle) playlist=new Playlist();
        queue=queue.then(async()=>{
            if (stale()) return;
            const image=await playlist.pick(next.folder,current,next.shuffle,advance,stale);
            if (stale()) return;
            if (!image) {
                clear();
                warn(`Kwon 未找到可读图片。请检查本地路径、图片格式和 ${limitMiB} MiB 大小限制。`);
            } else {
                warning=undefined;
                if (!next.transitionMs) stopFade();
                if (current!==image || next.opacity!==applied?.opacity || next.fit!==applied?.fit || next.scope!==applied?.scope) {
                    const old=layer;
                    // A rapid Next must start a fresh opacity transition even
                    // when the renderer batches removal and creation together.
                    if (fading) pseudo=pseudo==='::before'?'::after':'::before';
                    stopFade();
                    if (current && current!==image && next.scope===applied.scope && next.transitionMs) {
                        fading=outgoing(current,next,pseudo);
                        finish=setTimeout(stopFade,next.transitionMs+120);
                    }
                    layer=decoration(image,next);
                    current=image;
                    applied=next;
                    old?.dispose();
                }
            }
            if (!stale() && next.interval) timer=setTimeout(()=>request(true),next.interval);
        }).catch(error=>{
            if (!stale()) {
                clear();
                warn('Kwon 背景暂时无法显示。请检查当前编辑器版本和图片设置。');
                console.warn('Kwon background',error.code || error.name);
            }
        });
        return queue;
    }
    async function choose(single) {
        const result=await vscode.window.showOpenDialog({
            canSelectFiles:single,canSelectFolders:!single,canSelectMany:false,
            title:'Kwon 背景',openLabel:single?'选择图片':'选择图片文件夹',
            filters:single ? {'图片':['png','jpg','jpeg','webp']} : undefined,
            availableFileSystems:['file']
        });
        if (disposed || !result?.length || result[0].scheme!=='file') return;
        const folder=result[0].fsPath;
        const valid=await new Playlist().pick(folder,undefined,false,false,()=>disposed);
        if (disposed) return;
        if (!valid) {
            vscode.window.showWarningMessage(`请选用不超过 ${limitMiB} MiB 的本地 PNG、JPEG、WebP 或包含这些图片的目录。`);
            return;
        }
        await update('folder',folder);
        await update('enabled',true);
        await request();
    }
    const command=(name,fn)=>vscode.commands.registerCommand('kwon.background.'+name,fn);
    context.subscriptions.push(
        command('chooseFolder',()=>choose(false)),
        command('chooseImage',()=>choose(true)),
        command('toggle',async()=>{
            const cfg=settings();
            if (!cfg.enabled && !cfg.folder) return choose(false);
            await update('enabled',!cfg.enabled);
            await request();
        }),
        command('next',()=>{
            if (!settings().enabled) {
                vscode.window.setStatusBarMessage('Kwon 图片背景已关闭。请先开启背景。',2500);
                return;
            }
            return request(true);
        }),
        vscode.workspace.onDidChangeConfiguration(e=>{
            if (e.affectsConfiguration('kwon.background')) request();
        }),
        {dispose(){disposed=true;revision++;clear();}}
    );
    request();
}

module.exports={register};
