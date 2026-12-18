'use strict';
const fs = require('node:fs/promises');
const path = require('node:path');

const limitMiB = 24;
const limit = limitMiB * 1024 * 1024;
const formats = /\.(png|jpe?g|webp)$/i;
const collator = new Intl.Collator('zh-CN', {numeric:true});
const isLocal = p => process.platform==='win32' ? /^[a-z]:[\\/]/i.test(p) :
    path.isAbsolute(p) && !p.startsWith('//');

// Do not give the renderer a filesystem path, a URL from settings, or an SVG.
async function files(source) {
    if (!isLocal(source)) return [];
    const resolved = await fs.realpath(source);
    if (!isLocal(resolved)) return [];
    const info = await fs.lstat(resolved);
    if (info.isFile()) return formats.test(resolved) ? [resolved] : [];
    if (!info.isDirectory()) return [];
    const entries = await fs.readdir(resolved,{withFileTypes:true});
    return entries.filter(e=>e.isFile() && formats.test(e.name))
        .map(e=>path.join(resolved,e.name)).sort(collator.compare);
}

function mime(bytes) {
    if (bytes.length<24) return;
    if (bytes.subarray(0,8).equals(Buffer.from('89504e470d0a1a0a','hex')) &&
        bytes.toString('latin1',12,16)==='IHDR' && bytes.includes('IEND',24))
        return 'image/png';
    if (bytes[0]===0xff && bytes[1]===0xd8 && bytes[2]===0xff &&
        bytes.includes(Buffer.from([0xff,0xd9]),3)) return 'image/jpeg';
    if (bytes.toString('latin1',0,4)==='RIFF' && bytes.toString('latin1',8,15)==='WEBPVP8' &&
        bytes.readUInt32LE(4)+8<=bytes.length) return 'image/webp';
}

async function read(file,previous) {
    const stat=await fs.lstat(file);
    if (!stat.isFile() || !stat.size || stat.size>limit) return;
    const revision=stat.size+':'+stat.mtimeMs;
    if (file===previous?.file && previous.revision===revision) return previous;
    const bytes=await fs.readFile(file);
    if (bytes.length>limit) return;
    const type=mime(bytes);
    if (type) return {file,revision,uri:'data:'+type+';base64,'+bytes.toString('base64')};
}

// A generator only commits the entries actually consumed. If the remaining
// files are all invalid, start a new round before reusing an earlier picture.
class Playlist {
    constructor(random=Math.random) {
        this.random=random;
        this.remaining=null;
    }
    *order(paths,current,shuffle,advance) {
        const at=paths.indexOf(current);
        if (!shuffle) {
            const start=at<0 ? 0 : (at+Number(advance))%paths.length;
            yield* paths.slice(start);
            yield* paths.slice(0,start);
            return;
        }
        if (!this.remaining) this.remaining=new Set(paths);
        if (!advance && at>=0) {
            this.remaining.delete(current);
            yield current;
        }
        for (let round=0;round<2;round++) {
            if (round===1) this.remaining=new Set(paths);
            const choices=paths.filter(p=>p!==current && this.remaining.has(p));
            for (let i=choices.length-1;i>=0;i--) {
                const j=Math.floor(this.random()*(i+1));
                const file=choices[j];
                choices[j]=choices[i];
                this.remaining.delete(file);
                yield file;
            }
        }
        // A directory may contain only one readable image.
        if (advance && at>=0) {
            this.remaining.delete(current);
            yield current;
        }
    }
    async pick(source,previous,shuffle,advance,cancelled) {
        const paths=await files(source).catch(()=>[]);
        if (cancelled()) return;
        const attempted=new Set();
        for (const file of this.order(paths,previous?.file,shuffle,advance)) {
            if (cancelled()) return;
            if (attempted.has(file)) continue;
            attempted.add(file);
            const result=await read(file,previous).catch(()=>undefined);
            if (result) return result;
        }
    }
}

module.exports={Playlist,limitMiB};
