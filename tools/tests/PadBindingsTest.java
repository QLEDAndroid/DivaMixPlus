package org.megamix.launcher;
public class PadBindingsTest {
    private static void check(boolean ok){if(!ok)throw new AssertionError();}
    public static void main(String[] args){
        String layout=PadBindings.DEFAULT;
        check(PadBindings.label(layout,0).equals("B")&&PadBindings.label(layout,1).equals("A"));
        layout=PadBindings.bind(layout,8,-1);
        check(PadBindings.label(layout,8).equals("None"));
        check(PadBindings.targets(layout,1<<8)==0);
        layout=PadBindings.bind(layout,8,6);
        check(PadBindings.label(layout,8).equals("L1")&&PadBindings.label(layout,6).equals("None"));
        check(PadBindings.targets(layout,1<<6)==1<<8);
        check(PadBindings.targets(layout,0)==0);
        check(PadBindings.targets(PadBindings.DEFAULT,0xffff)==0xffff);
        layout=PadBindings.bind(layout,6,8);
        check(PadBindings.label(layout,6).equals("L2")&&PadBindings.label(layout,8).equals("L1"));
        for(int target=0;target<16;target++)for(int source=0;source<16;source++){
            String m=PadBindings.bind(PadBindings.DEFAULT,target,source);
            check(PadBindings.valid(m)&&PadBindings.label(m,target).equals(PadBindings.SOURCE[source]));
            check(PadBindings.targets(m,1<<source)==1<<target);
        }
        check(PadBindings.axes(.8f,0,0,-1)==(256|8192));
        check(PadBindings.axes(0,.8f,-1,0)==(512|4096));
        check(PadBindings.targets(layout,PadBindings.axes(.8f,1,1,-1)|4)==(64|512|16384|8192|4));
        check(PadBindings.valid(PadBindings.PRESET_PS));
        check(PadBindings.targetLabel(0,true).equals("\u25cb")&&PadBindings.targetLabel(1,true).equals("\u00d7"));
        check(PadBindings.targetLabel(2,true).equals("\u25b3")&&PadBindings.targetLabel(3,true).equals("\u25a1"));
        check(PadBindings.targetLabel(6,true).equals("L1")&&PadBindings.targetLabel(7,true).equals("R1"));
        check(PadBindings.targetLabel(8,true).equals("L2")&&PadBindings.targetLabel(9,true).equals("R2"));
        check(PadBindings.label(PadBindings.PRESET_PS,0,true).equals("\u25cb"));
        check(PadBindings.label(PadBindings.PRESET_PS,1,true).equals("\u00d7"));
        check(PadBindings.label(PadBindings.PRESET_PS,2,true).equals("\u25b3"));
        check(PadBindings.label(PadBindings.PRESET_PS,3,true).equals("\u25a1"));
        System.out.println("256 controller bindings, reassignment, clear, triggers, hat and PlayStation preset passed.");
    }
}
