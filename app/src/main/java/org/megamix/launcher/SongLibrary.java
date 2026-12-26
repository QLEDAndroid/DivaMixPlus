package org.megamix.launcher;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.*;
import java.util.*;
import java.util.regex.*;

/** Android file overlay equivalent of DatabaseLoader and PvLoader. Keep PV IDs
 * in the stock range for the score, selection and thumbnail tables. */
final class SongLibrary {
    static final Pattern ENTRY=Pattern.compile("pv_([0-9]{1,8})\\.([a-zA-Z0-9_.]+)=(.*)");
    static final int MAX_THUMBS=24;
    static final class Song {
        final File root;
        final int id;
        int slot;
        final Map<String,String> values=new LinkedHashMap<>();
        Song(File root,int id){this.root=root;this.id=id;}
        String code(){return String.format(Locale.ROOT,"%03d",slot);}
        private static File checkInRoot(File baseRoot,String path) throws IOException {
            File f=ModuleLibrary.findFile(baseRoot,path);
            if(f==null)return null;
            File canon=f.getCanonicalFile();
            if(!canon.toPath().startsWith(baseRoot.getCanonicalFile().toPath()) || !canon.isFile())return null;
            return canon;
        }
        File findAsset(String path,List<File> layers,File rom) throws IOException {
            if(path==null)return null;
            String norm=path.trim().replace('\\','/');
            if(norm.isEmpty() || !norm.toLowerCase(Locale.ROOT).startsWith("rom/") || norm.contains(":")
                || Arrays.asList(norm.split("/")).contains(".."))
                throw new IOException("Invalid custom song asset path.");
            File hit=checkInRoot(root,norm);
            if(hit!=null)return hit;
            if(layers!=null){
                for(File layer:layers){
                    if(layer==null || layer.equals(root))continue;
                    hit=checkInRoot(layer,norm);
                    if(hit!=null)return hit;
                }
            }
            if(rom!=null){
                hit=checkInRoot(rom,norm);
                if(hit!=null)return hit;
                File rs=new File(rom,"rom_switch");
                if(rs.isDirectory()){
                    hit=checkInRoot(rs,norm);
                    if(hit!=null)return hit;
                }
                File parent=rom.getParentFile();
                File aoc=parent!=null?new File(parent,"aoc"):null;
                File[] packs=aoc!=null && aoc.isDirectory()?aoc.listFiles():null;
                if(packs!=null){
                    for(File pack:packs){
                        if(!pack.isDirectory() || !pack.getName().matches("[0-9]{1,4}"))continue;
                        hit=checkInRoot(pack,norm);
                        if(hit!=null)return hit;
                        File prs=new File(pack,"rom_switch");
                        if(prs.isDirectory()){
                            hit=checkInRoot(prs,norm);
                            if(hit!=null)return hit;
                        }
                    }
                }
            }
            return null;
        }
        void normalizeMovie() throws IOException { normalizeMovie(null,null); }
        void normalizeMovie(List<File> layers,File rom) throws IOException {
            String requested=values.getOrDefault("movie_file_name","").trim().replace('\\','/');
            String stem=String.format(Locale.ROOT,"rom/movie/pv_%03d",id);
            if(!requested.isEmpty()){
                if(!requested.toLowerCase(Locale.ROOT).startsWith("rom/") || requested.contains("..") || requested.contains(":"))
                    throw new IOException("Invalid movie path for song "+id+".");
                if(findAsset(requested,layers,rom)==null){
                    // Some PC packs list an MP4 but ship the corresponding USM.
                    String alt=requested.replaceFirst("(?i)\\.mp4$",".usm");
                    if(findAsset(alt,layers,rom)==null)alt=requested.replaceFirst("(?i)\\.usm$",".mp4");
                    if(findAsset(alt,layers,rom)!=null)requested=alt;
                }
            }else{
                boolean usm=findAsset(stem+".usm",layers,rom)!=null,mp4=findAsset(stem+".mp4",layers,rom)!=null;
                if(usm==mp4)return;
                requested=stem+(usm?".usm":".mp4");
            }
            values.put("movie_file_name",requested);
            if(!StageLibrary.has(root))values.putIfAbsent("movie_surface","FRONT");
            if(!values.containsKey("stage") && !values.containsKey("pv_expression.file_name")
                && values.values().contains("CMN_POSE_DEFAULT_T"))values.putIfAbsent("movie_pv_type","ONLY");
        }
        File asset(String path) throws IOException { return asset(path,null,null); }
        File asset(String path,List<File> layers,File rom) throws IOException {
            if(path==null || !path.toLowerCase(Locale.ROOT).startsWith("rom/") || path.contains("\\") || path.contains(":")
                || Arrays.asList(path.split("/")).contains(".."))throw new IOException("Invalid custom song asset path.");
            File file=findAsset(path,layers,rom);
            if(file==null)throw new IOException("Missing asset for song "+id+".");
            return file;
        }
        void validate() throws IOException { validate(null,null,false); }
        void validate(List<File> layers,File rom,boolean stockOverride) throws IOException {
            normalizeMovie(layers,rom);
            if(StageLibrary.has(root)){
                String exp=values.get("pv_expression.file_name");
                if(exp!=null && exp.matches("rom/pv_expression/exp_PV[0-9]+[.]bin") && findAsset(exp,layers,rom)==null)
                    values.remove("pv_expression.file_name");
            }
            if(!stockOverride && !values.containsKey("song_name") && !values.containsKey("song_name_en"))
                throw new IOException("Missing song title for PV "+id+".");
            if(!stockOverride || values.containsKey("song_file_name"))
                asset(values.get("song_file_name"),layers,rom);
            int charts=0;
            for(Map.Entry<String,String> row:values.entrySet()){
                String key=row.getKey();
                if(key.endsWith(".script_file_name")){asset(row.getValue(),layers,rom);charts++;}
                else if(key.endsWith(".song_file_name") || key.equals("movie_file_name"))asset(row.getValue(),layers,rom);
            }
            if(!stockOverride && charts==0)throw new IOException("No playable charts for PV "+id+".");
        }
    }
    interface Video { void convert(File source,File target) throws IOException; }
    final TreeMap<Integer,Song> songs=new TreeMap<>();
    final File root;
    int thumbnails;
    int stockOverrides;
    String profile;
    SongLibrary(File root){this.root=root;}
    static String read(File f) throws IOException {
        if(f.length()>16*1024*1024)throw new IOException("Oversized song database.");
        byte[] raw=Files.readAllBytes(f.toPath());
        return new String(raw,raw.length>=2 && raw[0]==-1 && raw[1]==-2
            ?StandardCharsets.UTF_16LE:StandardCharsets.UTF_8).replace("\ufeff","");
    }
    static void write(File file,byte[] data) throws IOException {
        Files.createDirectories(file.getParentFile().toPath());
        Files.write(file.toPath(),data);
    }
    static String digest(String text) {
        try {
            byte[] d=MessageDigest.getInstance("SHA-256").digest(text.getBytes(StandardCharsets.UTF_8));
            StringBuilder key=new StringBuilder();
            for(int i=0;i<16;i++)key.append(String.format(Locale.ROOT,"%02x",d[i]&255));
            return key.toString();
        }catch(NoSuchAlgorithmException e){throw new AssertionError(e);}
    }
    void discover(List<File> layers) throws IOException {
        for(File layer:layers){
            File file=ModuleLibrary.findFile(layer,"rom/mod_pv_db.txt");
            if(file==null)continue;
            Set<Integer> touched=new HashSet<>();
            for(String line:read(file).split("\\r?\\n")){
                Matcher m=ENTRY.matcher(line.trim());
                if(!m.matches())continue;
                int id=Integer.parseInt(m.group(1));
                Song song=songs.computeIfAbsent(id,k->new Song(layer,k));
                if(song.root.equals(layer)){song.values.put(m.group(2),m.group(3));touched.add(id);}
                if(songs.size()>4096)throw new IOException("Too many custom songs. Enable fewer packs.");
            }
            for(int id:touched){
                Song s=songs.get(id);
                if(s!=null && !s.values.containsKey("song_name") && !s.values.containsKey("song_name_en")
                        && s.values.keySet().stream().noneMatch(k->k.endsWith(".script_file_name"))
                        && s.values.keySet().stream().anyMatch(k->k.startsWith("another_song."))){
                    songs.remove(id);
                }
            }
        }
    }
    private static String applyStockOverrides(String base,Map<Integer,Song> overrides){
        if(overrides.isEmpty())return base;
        Map<Integer,Map<String,String>> remaining=new HashMap<>();
        for(Map.Entry<Integer,Song> e:overrides.entrySet())
            remaining.put(e.getKey(),new TreeMap<>(e.getValue().values));
        StringBuilder out=new StringBuilder(base.length()+16384);
        String[] lines=base.split("\\r?\\n");
        int lastPv=-1;
        for(String raw:lines){
            String trimmed=raw.trim();
            Matcher m=ENTRY.matcher(trimmed);
            if(m.matches()){
                int id=Integer.parseInt(m.group(1));
                if(lastPv!=-1 && lastPv!=id){
                    Map<String,String> rem=remaining.remove(lastPv);
                    if(rem!=null)for(Map.Entry<String,String> kv:rem.entrySet())
                        out.append(String.format(Locale.ROOT,"pv_%03d.%s=%s\n",lastPv,kv.getKey(),kv.getValue()));
                }
                lastPv=id;
                Map<String,String> ov=remaining.get(id);
                if(ov!=null && ov.containsKey(m.group(2))){
                    String val=ov.remove(m.group(2));
                    out.append(String.format(Locale.ROOT,"pv_%03d.%s=%s\n",id,m.group(2),val));
                    continue;
                }
            }
            out.append(raw).append('\n');
        }
        if(lastPv!=-1){
            Map<String,String> rem=remaining.remove(lastPv);
            if(rem!=null)for(Map.Entry<String,String> kv:rem.entrySet())
                out.append(String.format(Locale.ROOT,"pv_%03d.%s=%s\n",lastPv,kv.getKey(),kv.getValue()));
        }
        return out.toString();
    }
    void build(File rom,List<File> layers,Video video) throws IOException {
        discover(layers);
        if(songs.isEmpty())return;
        File original=ModuleLibrary.findFile(rom,"rom_switch/rom/pv_db.txt");
        if(original==null)original=new File(rom,"rom_switch/rom/pv_db.txt");
        for(File layer:layers){
            File candidate=ModuleLibrary.findFile(layer,"rom_switch/rom/pv_db.txt");
            if(candidate==null)candidate=ModuleLibrary.findFile(layer,"rom/pv_db.txt");
            if(candidate!=null){original=candidate;break;}
        }
        String base=read(original);
        Set<Integer> baseIds=new HashSet<>();
        Matcher ids=Pattern.compile("(?m)^pv_([0-9]+)\\.").matcher(base);
        while(ids.find())baseIds.add(Integer.parseInt(ids.group(1)));
        Set<Integer> used=new HashSet<>(baseIds);
        // Reserve every song represented by a stock thumbnail, including DLC.
        File spr=ModuleLibrary.findFile(rom,"rom_switch/rom/2d/spr_db.bin");
        if(spr!=null){
            Matcher thumbs=Pattern.compile("SPR_SEL_PVTMB_([0-9]{3})").matcher(
                new String(Files.readAllBytes(spr.toPath()),StandardCharsets.ISO_8859_1));
            while(thumbs.find())used.add(Integer.parseInt(thumbs.group(1)));
        }

        // Separate stock-PV overrides (e.g., edits to pv_739) from brand-new custom songs.
        Map<Integer,Song> overrides=new LinkedHashMap<>();
        Iterator<Map.Entry<Integer,Song>> it=songs.entrySet().iterator();
        while(it.hasNext()){
            Map.Entry<Integer,Song> e=it.next();
            if(baseIds.contains(e.getKey())){
                Song ov=e.getValue();
                ov.slot=ov.id;
                ov.validate(layers,rom,true);
                String movie=ov.values.get("movie_file_name");
                if(movie!=null && movie.toLowerCase(Locale.ROOT).endsWith(".usm")){
                    String output="rom/movie/divamix_"+ov.id+".mp4";
                    File dest=new File(root,output);
                    Files.createDirectories(dest.getParentFile().toPath());
                    video.convert(ov.asset(movie,layers,rom),dest);
                    ov.values.put("movie_file_name",output);
                }
                overrides.put(e.getKey(),ov);
                it.remove();
            }
        }
        stockOverrides=overrides.size();
        if(!overrides.isEmpty())base=applyStockOverrides(base,overrides);
        if(songs.isEmpty()){
            if(stockOverrides>0)write(new File(root,"rom_switch/rom/pv_db.txt"),base.getBytes(StandardCharsets.UTF_8));
            return;
        }

        StringBuilder map=new StringBuilder();
        TreeMap<Integer,StringBuilder> custom=new TreeMap<>();
        int next=833;
        for(Song song:songs.values()){
            song.validate(layers,rom,false);
            // The stage, camera and motion selectors use the original PV number.
            if(StageLibrary.has(song.root)){
                if(song.id<=0||!used.add(song.id))throw new IOException("3D song slot "+song.id+" is already occupied.");
                song.slot=song.id;
            }
        }
        for(Song song:songs.values()){
            if(!StageLibrary.has(song.root)){
                while(used.contains(next))next++;
                song.slot=next++;
                used.add(song.slot);
            }
            map.append(song.id).append('=').append(song.slot).append('\n');
            String movie=song.values.get("movie_file_name");
            if(movie!=null && movie.toLowerCase(Locale.ROOT).endsWith(".usm")){
                String output="rom/movie/divamix_"+song.id+".mp4";
                File dest=new File(root,output);
                Files.createDirectories(dest.getParentFile().toPath());
                video.convert(song.asset(movie,layers,rom),dest);
                song.values.put("movie_file_name",output);
            }
            StringBuilder db=new StringBuilder();
            custom.put(song.slot,db);
            song.values.put("pack","1");
            song.values.remove("mdata.flag");
            song.values.remove("rank_board_id");
            for(Map.Entry<String,String> entry:new TreeMap<>(song.values).entrySet())
                db.append("pv_").append(song.code()).append('.').append(entry.getKey()).append('=')
                  .append(entry.getValue()).append('\n');
        }
        // A reader scanning forward by PV number can miss 800..831 if
        // those entries are appended after 832. Preserve stock ordering.
        StringBuilder db=new StringBuilder(base.length()+65536);
        Matcher entries=Pattern.compile("(?m)^pv_(\\d+)\\.").matcher(base);
        int start=0;
        while(!custom.isEmpty()&&entries.find()){
            int number=Integer.parseInt(entries.group(1));
            if(custom.firstKey()>=number)continue;
            db.append(base,start,entries.start());start=entries.start();
            while(!custom.isEmpty()&&custom.firstKey()<number)db.append(custom.pollFirstEntry().getValue());
        }
        db.append(base,start,base.length()).append('\n');
        for(StringBuilder group:custom.values())db.append(group);
        profile=digest(map.toString());
        write(new File(root,"slots.txt"),map.toString().getBytes(StandardCharsets.UTF_8));
        write(new File(root,"rom_switch/rom/pv_db.txt"),db.toString().getBytes(StandardCharsets.UTF_8));
        SongSprites.merge(this,rom);
        try{StageLibrary.merge(this,rom);}
        catch(IndexOutOfBoundsException | java.nio.BufferOverflowException | IllegalArgumentException bad){
            throw new IOException("Invalid 3D song table. Disable the affected pack.",bad);
        }
    }
}
