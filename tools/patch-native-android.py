#!/usr/bin/env python3
"""Attach Android callback entry points to the pinned, fully merged Brisk C engine.

Run after prepare_brisk_native.py, patch-native-compat.py, patch-native-stream.py.
Does not alter the desktop game and does not compile the ARM platform itself.
"""
import argparse
from pathlib import Path

def replace_once(text, before, after, label):
    if after in text: return text
    count = text.count(before)
    if count != 1:
        raise RuntimeError(f"{label}: pinned native source mismatch ({count} anchors)")
    return text.replace(before, after)

def patch_android_key_update(text):
    """Select the Android input mask without losing the shared KEYINPUT write."""
    desktop = '''    const uint16_t keys = state.source == INPUT_SOURCE_HOST ? read_host_keys()
        : brisk_reader_started ? (uint16_t)SDL_AtomicGet(&brisk_keys) : state.script_keys;'''
    write = "\n    write_keyinput(overlay_game_keys(keys));"
    android = '''#ifdef BRISK_ANDROID
    const uint16_t keys = state.source == INPUT_SOURCE_HOST ? read_host_keys() : brisk_android_keymask();
#else
''' + desktop + "\n#endif"
    return replace_once(text, desktop + write, android + write, "Android native keys")


def patch_android_mon_animation(text):
    """Preserve the full ASLR sprite pointer for the front/back animation task."""
    text = replace_once(text, '#include "global.h"',
        '#include "global.h"\n#ifdef BRISK_ANDROID\n#include <string.h>\n#endif',
        "Android animation pointer memcpy declaration")
    field = "#define tSpeciesId data[5]"
    text = replace_once(text, field, field + '''
#ifdef BRISK_ANDROID
// Task_HandleMonAnimation and its launchers only use slots 0 through 5.
// memcpy avoids aliasing/alignment assumptions about the s16 task array.
enum { MON_ANIM_POINTER_SLOT = 6 };
_Static_assert(sizeof(gTasks[0].data) >= sizeof(struct Sprite *)
    + MON_ANIM_POINTER_SLOT * sizeof(gTasks[0].data[0]),
    "Pokemon animation task has no room for its native sprite pointer");

static void SetAndroidMonAnimSprite(u8 taskId, struct Sprite *sprite)
{
    memcpy(&gTasks[taskId].data[MON_ANIM_POINTER_SLOT], &sprite, sizeof(sprite));
}

static struct Sprite *GetAndroidMonAnimSprite(u8 taskId)
{
    struct Sprite *sprite;
    memcpy(&sprite, &gTasks[taskId].data[MON_ANIM_POINTER_SLOT], sizeof(sprite));
    return sprite;
}
#endif''', "Android animation full-width task fields")
    read = "    struct Sprite *sprite = ANIM_SPRITE(taskId);"
    text = replace_once(text, read,
        "#ifdef BRISK_ANDROID\n"
        "    struct Sprite *sprite = GetAndroidMonAnimSprite(taskId);\n"
        "#else\n" + read + "\n#endif", "Android animation pointer reader")
    legacy = ("    gTasks[taskId].tPtrHi = (u32)(sprite) >> 16;\n"
              "    gTasks[taskId].tPtrLo = (u32)(sprite);")
    full = ("#ifdef BRISK_ANDROID\n"
            "    SetAndroidMonAnimSprite(taskId, sprite);\n"
            "#else\n" + legacy + "\n#endif")
    if text.count(full) == 2:
        return text
    if text.count(full) != 0 or text.count(legacy) != 2:
        raise RuntimeError("Android animation: expected front and back sprite task writers")
    return text.replace(legacy, full)


def patch_android_door_animation(text):
    """Keep both door-animation pointers intact under Android ARM64 ASLR."""
    text = replace_once(text, '#include "global.h"',
        '#include "global.h"\n#ifdef BRISK_ANDROID\n#include <string.h>\n#endif',
        "Android door pointer memcpy declaration")
    field = "#define tY data[7]"
    text = replace_once(text, field, field + '''
#ifdef BRISK_ANDROID
// Door task state uses slots 0 through 7; the remaining two 4-halfword
// slots carry the native pointers without changing the common task layout.
enum { ANDROID_DOOR_FRAMES_SLOT = 8, ANDROID_DOOR_GFX_SLOT = 12 };
_Static_assert(sizeof(struct DoorAnimFrame *) <=
    (ANDROID_DOOR_GFX_SLOT - ANDROID_DOOR_FRAMES_SLOT) * sizeof(gTasks[0].data[0]),
    "Door task frame pointer would overlap the graphics pointer");
_Static_assert(sizeof(gTasks[0].data) >= sizeof(struct DoorGraphics *)
    + ANDROID_DOOR_GFX_SLOT * sizeof(gTasks[0].data[0]),
    "Door task has no room for its native graphics pointer");
#endif''', "Android door full-width task fields")
    reader = (
        "    struct DoorAnimFrame *frames = (struct DoorAnimFrame *)(tFramesHi << 16 | tFramesLo);\n"
        "    struct DoorGraphics *gfx = (struct DoorGraphics *)(tGfxHi << 16 | tGfxLo);")
    text = replace_once(text, reader, '''#ifdef BRISK_ANDROID
    struct DoorAnimFrame *frames;
    struct DoorGraphics *gfx;
    memcpy(&frames, &data[ANDROID_DOOR_FRAMES_SLOT], sizeof(frames));
    memcpy(&gfx, &data[ANDROID_DOOR_GFX_SLOT], sizeof(gfx));
#else
''' + reader + "\n#endif", "Android door full-width readers")
    writer = ("        tFramesLo = (u32)frames;\n"
              "        tFramesHi = (u32)frames >> 16;\n\n"
              "        tGfxLo = (u32)gfx;\n"
              "        tGfxHi = (u32)gfx >> 16;")
    return replace_once(text, writer, '''#ifdef BRISK_ANDROID
        memcpy(&data[ANDROID_DOOR_FRAMES_SLOT], &frames, sizeof(frames));
        memcpy(&data[ANDROID_DOOR_GFX_SLOT], &gfx, sizeof(gfx));
#else
''' + writer + "\n#endif", "Android door full-width writers")


def patch_android_task_followup(text):
    """Store real Android TaskFunc values without using 16-bit task args."""
    if "sBriskAndroidTaskFollowup" in text:
        return text
    for before, after, label in (
        ("COMMON_DATA struct Task gTasks[NUM_TASKS] = {0};",
         "COMMON_DATA struct Task gTasks[NUM_TASKS] = {0};\n"
         "#ifdef BRISK_ANDROID\n"
         "// Task data is a legacy 16-bit argument array, not pointer storage.\n"
         "static TaskFunc sBriskAndroidTaskFollowup[NUM_TASKS];\n"
         "#endif", "Android task followup storage"),
        ("        gTasks[i].func = TaskDummy;",
         "        gTasks[i].func = TaskDummy;\n#ifdef BRISK_ANDROID\n"
         "        sBriskAndroidTaskFollowup[i] = NULL;\n#endif",
         "Android task followup reset"),
        ("            gTasks[i].func = func;",
         "            gTasks[i].func = func;\n#ifdef BRISK_ANDROID\n"
         "            sBriskAndroidTaskFollowup[i] = NULL;\n#endif",
         "Android task followup slot reuse"),
        ("void SetTaskFuncWithFollowupFunc(u8 taskId, TaskFunc func, TaskFunc followupFunc)\n{\n"
         "    u8 followupFuncIndex = NUM_TASK_DATA - 2; // Should be const.\n",
         "void SetTaskFuncWithFollowupFunc(u8 taskId, TaskFunc func, TaskFunc followupFunc)\n{\n"
         "#ifdef BRISK_ANDROID\n"
         "    sBriskAndroidTaskFollowup[taskId] = followupFunc;\n#else\n"
         "    u8 followupFuncIndex = NUM_TASK_DATA - 2; // Should be const.\n",
         "Android task followup setter"),
        ("    gTasks[taskId].func = func;\n}",
         "#endif\n    gTasks[taskId].func = func;\n}",
         "Android task followup setter tail"),
        ("    u8 followupFuncIndex = NUM_TASK_DATA - 2; // Should be const.\n\n"
         "    gTasks[taskId].func = (TaskFunc)",
         "#ifdef BRISK_ANDROID\n"
         "    gTasks[taskId].func = sBriskAndroidTaskFollowup[taskId];\n#else\n"
         "    u8 followupFuncIndex = NUM_TASK_DATA - 2; // Should be const.\n\n"
         "    gTasks[taskId].func = (TaskFunc)",
         "Android task followup switch"),
        ("gTasks[taskId].data[followupFuncIndex + 1] << 16));\n}",
         "gTasks[taskId].data[followupFuncIndex + 1] << 16));\n#endif\n}",
         "Android task followup switch tail"),
    ):
        text = replace_once(text, before, after, label)
    return text


def patch_android_saved_object_scripts(text):
    """Restore map scripts without reading past the actual map templates."""
    before = (
        "    for (i = 0; i < OBJECT_EVENT_TEMPLATES_COUNT; i++)\n"
        "        savObjTemplates[i].script = mapHeaderObjTemplates[i].script;")
    after = (
        "#ifdef BRISK_ANDROID\n"
        "    // Save storage is fixed-size, but the map owns only objectEventCount entries.\n"
        "    const u32 mapObjectScriptCount = gMapHeader.events->objectEventCount;\n"
        "    for (i = 0; i < OBJECT_EVENT_TEMPLATES_COUNT; i++)\n"
        "    {\n"
        "        const struct ObjectEventTemplate *source = NULL;\n"
        "        if (mapHeaderObjTemplates != NULL && (u32)i < mapObjectScriptCount)\n"
        "        {\n"
        "            source = &mapHeaderObjTemplates[i];\n"
        "            if (source->kind == OBJ_KIND_CLONE)\n"
        "            {\n"
        "                // A clone marker contains coordinates and target IDs, not its script.\n"
        "                const struct MapHeader *target = Overworld_GetMapHeaderByGroupAndId(\n"
        "                    source->targetMapGroup, source->targetMapNum);\n"
        "                source = target != NULL && target->events != NULL\n"
        "                    && target->events->objectEvents != NULL\n"
        "                    ? FindObjectEventTemplateByLocalId(source->targetLocalId,\n"
        "                        target->events->objectEvents, target->events->objectEventCount)\n"
        "                    : NULL;\n"
        "            }\n"
        "        }\n"
        "        savObjTemplates[i].script = source != NULL ? source->script : NULL;\n"
        "    }\n"
        "#else\n" + before + "\n#endif")
    if "mapObjectScriptCount" in text:
        return text
    return replace_once(text, before, after, "Android saved object-event script bounds")


def patch_android_truck_save_layout(text):
    """Use the authored truck layout before trying to restore saved camera tiles."""
    before = """static void LoadSaveblockMapHeader(void)
{
    gMapHeader = *Overworld_GetMapHeaderByGroupAndId(gSaveBlock1Ptr->location.mapGroup, gSaveBlock1Ptr->location.mapNum);
    gMapHeader.mapLayout = GetMapLayout(gSaveBlock1Ptr->mapLayoutId);
    BriskRecordKantoMapVisit();
}"""
    after = """static void LoadSaveblockMapHeader(void)
{
    gMapHeader = *Overworld_GetMapHeaderByGroupAndId(gSaveBlock1Ptr->location.mapGroup, gSaveBlock1Ptr->location.mapNum);
#ifdef BRISK_ANDROID
    if (gMapHeader.mapLayoutId == LAYOUT_INSIDE_OF_TRUCK && !UseContinueGameWarp())
    {
        // This single map has no saved alternate layout. Do not use a stale
        // saved layout number as an index, or restore its cached tile window
        // against a different shape. A valid save keeps its tile and cache.
        const struct MapLayout *layout = GetMapLayout(gMapHeader.mapLayoutId);
        const bool8 badPosition = gSaveBlock1Ptr->pos.x < 0
            || gSaveBlock1Ptr->pos.y < 0
            || gSaveBlock1Ptr->pos.x >= layout->width
            || gSaveBlock1Ptr->pos.y >= layout->height;
        if (badPosition || gSaveBlock1Ptr->mapLayoutId != gMapHeader.mapLayoutId)
            CpuFill16(0, gSaveBlock1Ptr->mapView, sizeof(gSaveBlock1Ptr->mapView));
        if (badPosition)
        {
            gSaveBlock1Ptr->pos.x = layout->width / 2;
            gSaveBlock1Ptr->pos.y = layout->height / 2;
        }
        gSaveBlock1Ptr->mapLayoutId = gMapHeader.mapLayoutId;
        gMapHeader.mapLayout = layout;
    }
    else
#endif
        gMapHeader.mapLayout = GetMapLayout(gSaveBlock1Ptr->mapLayoutId);
    BriskRecordKantoMapVisit();
}"""
    return replace_once(text, before, after, "Android truck saved layout guard")


def patch_android_cold_truck_resume(text):
    """Rebuild scene-only truck objects on a cold Continue, without rewriting the save."""
    if "sBriskColdTruckContinue" in text:
        return text
    text = replace_once(text,
        "void CB2_ContinueSavedGame(void)\n{",
        "#ifdef BRISK_ANDROID\n"
        "static bool8 sBriskColdTruckContinue;\n"
        "#endif\n\n"
        "void CB2_ContinueSavedGame(void)\n{",
        "Android cold truck resume state")
    text = replace_once(text,
        "    LoadSaveblockMapHeader();\n    ClearDiveAndHoleWarps();",
        "    LoadSaveblockMapHeader();\n"
        "#ifdef BRISK_ANDROID\n"
        "    const bool8 restoreTruck = gMapHeader.mapLayoutId == LAYOUT_INSIDE_OF_TRUCK\n"
        "        && !UseContinueGameWarp();\n"
        "    sBriskColdTruckContinue = FALSE;\n"
        "#endif\n"
        "    ClearDiveAndHoleWarps();",
        "Android truck resume map")
    text = replace_once(text,
        "    else\n        LoadSaveblockObjEventScripts();\n\n    UnfreezeObjectEvents();",
        "    else\n"
        "    {\n"
        "#ifdef BRISK_ANDROID\n"
        "        if (restoreTruck)\n"
        "            LoadObjEventTemplatesFromHeader();\n"
        "        else\n"
        "#endif\n"
        "            LoadSaveblockObjEventScripts();\n"
        "    }\n\n    UnfreezeObjectEvents();",
        "Android truck actor templates")
    text = replace_once(text,
        "        gFieldCallback = FieldCB_FadeTryShowMapPopup;\n        SetMainCallback1(CB1_Overworld);",
        "        gFieldCallback = FieldCB_FadeTryShowMapPopup;\n"
        "#ifdef BRISK_ANDROID\n"
        "        sBriskColdTruckContinue = restoreTruck;\n"
        "#endif\n"
        "        SetMainCallback1(CB1_Overworld);",
        "Android truck resume selection")
    return replace_once(text,
        "        ResumeMap(FALSE);\n        InitObjectEventsReturnToField();\n"
        "        if (gFieldCallback == FieldCallback_UseFly)\n"
        "            RemoveFollowingPokemon();\n"
        "        else\n"
        "            UpdateFollowingPokemon();",
        "        ResumeMap(FALSE);\n"
        "#ifdef BRISK_ANDROID\n"
        "        if (sBriskColdTruckContinue)\n"
        "        {\n"
        "            sBriskColdTruckContinue = FALSE;\n"
        "            // Restore the player at the saved tile and rebuild the three\n"
        "            // cosmetic boxes. Do not replay the intro or load another map.\n"
        "            ResetInitialPlayerAvatarState();\n"
        "            InitObjectEventsLocal();\n"
        "        }\n"
        "        else\n"
        "#endif\n"
        "        {\n"
        "            InitObjectEventsReturnToField();\n"
        "            if (gFieldCallback == FieldCallback_UseFly)\n"
        "                RemoveFollowingPokemon();\n"
        "            else\n"
        "                UpdateFollowingPokemon();\n"
        "        }",
        "Android cold truck actor recreation")


def patch_android_callnative_matcher(text):
    """Compare the decoded function and the Android effect marker separately."""
    before = ("    u32 callnativeFunc = (((((script[4] << 8) + script[3]) << 8) + "
              "script[2]) << 8) + script[1];")
    after = (
        "#ifdef BRISK_ANDROID\n"
        "    const u32 operand = T1_READ_32(script + 1);\n"
        "    const uintptr_t nativeOperand = BRISK_DECODE_PACKED_PTR(operand);\n"
        "    return nativeOperand != 0\n"
        "        && script_tag_is_set(nativeOperand) == !!requestEffects\n"
        "        && script_tag_strip(nativeOperand) == (uintptr_t)funcPtr;\n"
        "#else\n" + before)
    if "const uintptr_t nativeOperand" in text:
        return text
    text = replace_once(text, before, after, "Android callnative matcher")
    return replace_once(text,
        "    if (callnativeFunc == targetFunc)\n        return TRUE;\n    return FALSE;\n}",
        "    if (callnativeFunc == targetFunc)\n        return TRUE;\n    return FALSE;\n#endif\n}",
        "Android callnative legacy matcher")


def patch_android_native_effect_operands(text):
    """Emit the same low-bit marker that Android's native script ABI reads."""
    before = r".4byte \func + ROM_SIZE"
    after = (".ifdef BRISK_ANDROID_ASM\n"
             "\t" r".4byte \func + 1" + "\n\t.else\n\t" + before + "\n\t.endif")
    # The only marked operands in this file are callnative and gotonative.
    if text.count(after) == 2:
        return text
    if text.count(before) != 2:
        raise RuntimeError("Android script effect operand macros changed")
    return text.replace(before, after)


def patch_android_packed_pointer_readers(text):
    anchor = "#define T1_READ_PTR(ptr) (u8 *) T1_READ_32(ptr)"
    decoder = """#ifdef BRISK_ANDROID
#include <stdint.h>
extern const uintptr_t brisk_android_pointer_table[];
extern const uintptr_t brisk_android_pointer_count;
static inline uintptr_t BriskDecodePackedPointer(uint32_t word)
{
    if ((word & UINT32_C(0xf0000000)) == UINT32_C(0xf0000000))
    {
        uint32_t index = word & UINT32_C(0x0fffffff);
        return index < brisk_android_pointer_count ? brisk_android_pointer_table[index] : 0;
    }
    return (uintptr_t)word;
}
#define BRISK_DECODE_PACKED_PTR(word) BriskDecodePackedPointer((uint32_t)(word))
#else
#define BRISK_DECODE_PACKED_PTR(word) (word)
#endif
#define T1_READ_PTR(ptr) (u8 *) BRISK_DECODE_PACKED_PTR(T1_READ_32(ptr))"""
    text = replace_once(text, anchor, decoder, "Android packed script decoder")
    text = replace_once(text, "#define T2_READ_PTR(ptr) (void *) T2_READ_32(ptr)",
                        "#define T2_READ_PTR(ptr) (void *) BRISK_DECODE_PACKED_PTR(T2_READ_32(ptr))",
                        "Android packed script pointer macro")
    # Read the high byte as unsigned to avoid signed-shift UB for token tags.
    text = text.replace("((ptr)[3] << 24)", "((u32)(ptr)[3] << 24)")
    return text


def patch(root):
    platform = root / "platform"
    path = platform / "video.c"
    text = path.read_text()
    text = replace_once(text, '#include <stdio.h>',
        '#include <stdio.h>\n#ifdef BRISK_ANDROID\n'
        'extern void brisk_android_deliver_frame(const uint16_t *frame);\n#endif',
        "Android frame callback")
    text = replace_once(text,
        '    if (state.headless) {\n        if (state.brisk_stream) {',
        '    if (state.headless) {\n#ifdef BRISK_ANDROID\n'
        '        brisk_android_deliver_frame(frame);\n#endif\n'
        '        if (state.brisk_stream) {', "Android native video")
    path.write_text(text)

    path = platform / "input.c"
    text = path.read_text()
    text = replace_once(text, '#include <stdio.h>',
        '#include <stdio.h>\n#ifdef BRISK_ANDROID\n'
        'extern uint16_t brisk_android_keymask(void);\n'
        'extern unsigned brisk_android_stream_speed(void);\n'
        'extern bool brisk_android_is_paused(void);\n'
        'extern bool brisk_android_is_muted(void);\n#endif',
        "Android input callbacks")
    base = '''unsigned input_brisk_speed(void) { return (unsigned)SDL_AtomicGet(&brisk_options) & 7u; }
bool input_brisk_paused(void) { return (SDL_AtomicGet(&brisk_options) & 8) != 0; }
bool input_brisk_muted(void) { return (SDL_AtomicGet(&brisk_options) & 16) != 0; }
bool input_brisk_active(void) { return getenv("BRISK_FRAME_STREAM") != NULL; }'''
    android = '''#ifdef BRISK_ANDROID
unsigned input_brisk_speed(void) { return brisk_android_stream_speed(); }
bool input_brisk_paused(void) { return brisk_android_is_paused(); }
bool input_brisk_muted(void) { return brisk_android_is_muted(); }
bool input_brisk_active(void) { return true; }
#else
''' + base + '''
#endif'''
    text = replace_once(text, base, android, "Android native control options")
    text = patch_android_key_update(text)
    path.write_text(text)

    # The existing desktop frame stream pauses before its frame step hook.
    # Android must be allowed to stop even while paused, or JNI shutdown hangs.
    path = platform / "frame.c"
    text = path.read_text()
    text = replace_once(text, '#include "input.h"',
        '#include "input.h"\n#ifdef BRISK_ANDROID\n'
        'extern bool brisk_android_stop_requested(void);\n#endif',
        "Android paused-stop declaration")
    paused = '    while (input_brisk_active() && input_brisk_paused()) {'
    patched = '''#ifdef BRISK_ANDROID
    while (input_brisk_active() && input_brisk_paused() && !brisk_android_stop_requested()) {
#else
''' + paused + '''
#endif'''
    text = replace_once(text, paused, patched, "Android paused-stop handling")
    path.write_text(text)

    path = platform / "main.c"
    text = path.read_text()
    text = replace_once(text, '#include "frame.h"',
        '#include "frame.h"\n#ifdef BRISK_ANDROID\n'
        'extern int brisk_android_frame_step(void *context);\n'
        'static enum frame_step_result brisk_android_step(void *context)\n'
        '{ return (enum frame_step_result)brisk_android_frame_step(context); }\n#endif',
        "Android frame-stop callback")
    text = replace_once(text, '    return frame_init(&config);',
        '    const int status = frame_init(&config);\n'
        '#ifdef BRISK_ANDROID\n'
        '    if (status == 0) frame_set_step_hook(brisk_android_step, NULL);\n'
        '#endif\n'
        '    return status;', "Android frame-stop integration")
    path.write_text(text)
    # Clang for Android/AArch64 cannot lower GCC's five-word
    # __builtin_setjmp buffer. Bionic setjmp requires a real jmp_buf.
    # Keep the desktop/GBA layout unchanged; ScriptEffectContext is
    # local to script.c and never serialized into a save file.
    path = root / "src" / "script.c"
    text = path.read_text()
    text = replace_once(text, '#include "script.h"',
        '#include "script.h"\n#ifdef BRISK_ANDROID\n#include <setjmp.h>\n#endif',
        "AArch64 script nonlocal-jump header")
    text = replace_once(text, '    intptr_t breakTo[5];',
        '#ifdef BRISK_ANDROID\n    jmp_buf breakTo;\n#else\n    intptr_t breakTo[5];\n#endif',
        "Android script jump buffer")
    text = replace_once(text,
        '    if (__builtin_setjmp(gScriptEffectContext->breakTo) == 0)',
        '    if (BRISK_EFFECT_SETJMP(gScriptEffectContext->breakTo) == 0)',
        "Android script effect setjmp")
    old = '__builtin_longjmp(gScriptEffectContext->breakTo, 1);'
    new = 'BRISK_EFFECT_LONGJMP(gScriptEffectContext->breakTo);'
    if text.count(old) != 2 and text.count(new) != 2:
        raise RuntimeError("Android script longjmp: pinned native source mismatch")
    text = text.replace(old, new)
    text = replace_once(text, 'struct ScriptEffectContext {',
        '#ifdef BRISK_ANDROID\n'
        '#define BRISK_EFFECT_SETJMP(buf) setjmp(buf)\n'
        '#define BRISK_EFFECT_LONGJMP(buf) longjmp((buf), 1)\n'
        '#else\n'
        '#define BRISK_EFFECT_SETJMP(buf) __builtin_setjmp(buf)\n'
        '#define BRISK_EFFECT_LONGJMP(buf) __builtin_longjmp((buf), 1)\n'
        '#endif\n'
        'struct ScriptEffectContext {',
        "Android script effect jump functions")
    path.write_text(text)
    # The desktop build's bit 25 tag is ambiguous under Android ASLR.
    # AArch64 functions are 4-byte aligned, leaving low bit 0 available.
    path = platform / "script_tag.h"
    text = path.read_text()
    text = replace_once(text, "#define SCRIPT_TAG UINT32_C(0x02000000)",
        "#ifdef BRISK_ANDROID\n#define SCRIPT_TAG ((uintptr_t)1)\n"
        "#else\n#define SCRIPT_TAG UINT32_C(0x02000000)\n#endif",
        "Android ASLR-safe native function tag")
    path.write_text(text)

    # Tag only 64-bit C function-pointer tables. Embedded 32-bit event
    # bytecode still needs a distinct ARM64 pointer-relocation solution.
    for relative, label, original in (
        ("data/script_cmd_table.inc", "script commands",
         r".8byte \value + ROM_SIZE"),
        ("data/specials.inc", "special commands",
         r".8byte \ptr + ROM_SIZE"),
    ):
        table = root / relative
        text = table.read_text()
        changed = (
            ".ifdef BRISK_ANDROID_ASM\n"
            + original.replace("ROM_SIZE", "1")
            + "\n.else\n" + original
            + "\n.endif"
        )
        text = replace_once(text, original, changed, "Android " + label + " tagged pointer table")
        table.write_text(text)

    # The Android assembler turns song-local 4-byte absolute pointers into
    # signed PC-relative offsets. Keep bytecode width and pattern stack intact.
    path = platform / "m4a" / "m4a_commands.c"
    text = path.read_text()
    text = replace_once(text,
        '    track->cmdPtr = (u8 *)(uintptr_t)target;',
        '#ifdef BRISK_ANDROID\n'
        '    track->cmdPtr = (u8 *)((uintptr_t)arg + (intptr_t)(int32_t)target);\n'
        '#else\n'
        '    track->cmdPtr = (u8 *)(uintptr_t)target;\n'
        '#endif', "Android relative song jumps")
    path.write_text(text)
    # Synthesized cry scripts use the same jump opcode as static song data.
    path = root / "src" / "m4a.c"
    text = path.read_text()
    text = replace_once(text,
        '    gPokemonCrySongs[i].gotoTarget = (u32)&gPokemonCrySongs[i].cont;',
        '#ifdef BRISK_ANDROID\n'
        '    gPokemonCrySongs[i].gotoTarget = (u32)((uintptr_t)&gPokemonCrySongs[i].cont - (uintptr_t)&gPokemonCrySongs[i].gotoTarget);\n'
        '#else\n'
        '    gPokemonCrySongs[i].gotoTarget = (u32)&gPokemonCrySongs[i].cont;\n'
        '#endif', "Android relative dynamic cry jumps")
    path.write_text(text)

    # A keysplit pointer lives in the four envelope bytes of ToneData plus
    # four existing tail-padding bytes. Give the high half an explicit C
    # field so struct assignment (ply_voice) copies the complete pointer.
    path = root / "include" / "gba" / "m4a_internal.h"
    text = path.read_text()
    text = replace_once(text,
        '    u8 release;\n};\n\n#define SOUND_CHANNEL_SF_START',
        '    u8 release;\n#ifdef BRISK_ANDROID\n    u32 keysplitHigh;\n#endif\n};\n\n#define SOUND_CHANNEL_SF_START',
        "Android keysplit high pointer word")
    path.write_text(text)
    path = root / "asm" / "macros" / "music_voice.inc"
    text = path.read_text()
    text = replace_once(text,
        '	.4byte \\keysplit_table_pointer  @ read as attack..release, four bytes\n	.space 4  @ Padding',
        '	.ifdef BRISK_ANDROID_ASM\n	.8byte \\keysplit_table_pointer\n	.else\n	.4byte \\keysplit_table_pointer  @ read as attack..release, four bytes\n	.space 4  @ Padding\n	.endif',
        "Android full keysplit pointer")
    path.write_text(text)
    path = platform / "m4a" / "m4a_note.c"
    text = path.read_text()
    text = replace_once(text,
        '    return (const u8 *)(uintptr_t)address;',
        '#ifdef BRISK_ANDROID\n    return (const u8 *)((uintptr_t)address | ((uintptr_t)tone->keysplitHigh << 32));\n#else\n    return (const u8 *)(uintptr_t)address;\n#endif',
        "Android keysplit pointer decoding")
    path.write_text(text)

    # Field-effect bytecode is not stored in saves or sent over link cable.
    # Widen its packed pointer operands and read them byte-by-byte on ARM64.
    path = root / "asm" / "macros" / "field_effect_script.inc"
    text = path.read_text()
    import re
    # Do not rewrite the retained desktop .4byte inside our own branch.
    if '.ifdef BRISK_ANDROID_ASM' not in text:
        text = re.sub(r'^(\s*)\.4byte (\\\w+)$',
                      lambda m: m[1] + '.ifdef BRISK_ANDROID_ASM\n\t.8byte ' + m[2] +
                      '\n\t.else\n\t.4byte ' + m[2] + '\n\t.endif', text, flags=re.M)
    path.write_text(text)
    path = root / "src" / "field_effect.c"
    text = path.read_text()
    text = replace_once(text,
        'u32 FieldEffectScript_ReadWord(u8 **script)\n{\n    return (*script)[0]\n         + ((*script)[1] << 8)\n         + ((*script)[2] << 16)\n         + ((*script)[3] << 24);\n}',
        '#ifdef BRISK_ANDROID\n#define FIELD_EFFECT_POINTER_BYTES 8\nstatic uintptr_t FieldEffectScript_ReadWord(u8 **script)\n{\n    uintptr_t value = 0;\n    for (unsigned i = 0; i < FIELD_EFFECT_POINTER_BYTES; i++)\n        value |= (uintptr_t)(*script)[i] << (8 * i);\n    return value;\n}\n#else\n#define FIELD_EFFECT_POINTER_BYTES 4\nu32 FieldEffectScript_ReadWord(u8 **script)\n{\n    return (*script)[0]\n         + ((*script)[1] << 8)\n         + ((*script)[2] << 16)\n         + ((*script)[3] << 24);\n}\n#endif',
        "Android field effect pointer decoding")
    start = text.index('void FieldEffectScript_LoadTiles(u8 **script)\n{')
    end = text.index('void FieldEffectFreeGraphicsResources(', start)
    part = text[start:end].replace('(*script) += 4;', '(*script) += FIELD_EFFECT_POINTER_BYTES;')
    part = part.replace('    u32 ptr = FieldEffectScript_ReadWord(&script);\n    if (ptr == (u32)FldEff_TallGrass)',
                        '    uintptr_t ptr = FieldEffectScript_ReadWord(&script);\n    if (ptr == (uintptr_t)FldEff_TallGrass)')
    text = text[:start] + part + text[end:]
    path.write_text(text)

    # Specials are numeric indices, not 16-bit pointers. Define their values
    # locally even in gift scripts, where the actual dispatch table is absent.
    path = root / "data" / "specials.inc"
    text = path.read_text()
    text = replace_once(text, '.if ALLOCATE_SPECIAL_TABLE\n\t.global SPECIAL_\\ptr',
        '.ifdef BRISK_ANDROID_ASM\n\t.set SPECIAL_\\ptr, __special__\n.endif\n.if ALLOCATE_SPECIAL_TABLE\n\t.global SPECIAL_\\ptr',
        "Android local special indices")
    path.write_text(text)

    # Mystery Gift virtual addresses must survive copying scripts into saves.
    # Encode offsets from a common origin, not from individual operands.
    path = root / "data" / "mystery_gift.s"
    text = path.read_text()
    text = replace_once(text, '\t.section .rodata\n',
        '\t.section .rodata\n#ifdef BRISK_ANDROID\n\t.set BRISK_ANDROID_GIFT, 1\nBriskGiftVirtualBase:\n#endif\n',
        "Android gift virtual origin")
    path.write_text(text)
    path = root / "asm" / "macros" / "event.inc"
    text = patch_android_native_effect_operands(path.read_text())
    def gift_virtual(match):
        body = match.group(0)
        if '.ifdef BRISK_ANDROID_GIFT' in body:
            return body
        return re.sub(r'^(\s*)\.4byte (\\\w+)$',
                      lambda m: m[1] + '.ifdef BRISK_ANDROID_GIFT\n\t.4byte ' + m[2] +
                      ' - BriskGiftVirtualBase\n\t.else\n\t.4byte ' + m[2] +
                      '\n\t.endif', body, flags=re.M)
    text = re.sub(r'(?m)^\s*\.macro (?:setvaddress|vgoto|vcall|vgoto_if|vcall_if|vmessage|vbuffermessage|vbufferstring)\b[^\n]*\n[\s\S]*?^\s*\.endm',
                  gift_virtual, text)
    path.write_text(text)
    path = root / "src" / "scrcmd.c"
    text = path.read_text()
    # Virtual address arithmetic must retain the entire host pointer.
    text = text.replace('static EWRAM_DATA u32 sAddressOffset', 'static EWRAM_DATA uintptr_t sAddressOffset')
    text = text.replace('u32 addr1 = (u32)ctx->scriptPtr - 1;', 'uintptr_t addr1 = (uintptr_t)ctx->scriptPtr - 1;')
    path.write_text(text)


    # The packed bytecode still occupies four bytes per operand. Only
    # pointer consumers decode the tagged table indexes; ordinary words
    # and virtual Mystery Gift offsets retain their numeric interpretation.
    path = root / "include" / "global.h"
    text = path.read_text()
    text = patch_android_packed_pointer_readers(text)
    path.write_text(text)

    path = root / "src" / "scrcmd.c"
    text = path.read_text()
    # Explicit casts are pointer operands. Do not change numeric ScriptReadWord
    # calls or the saved-script virtual-address expressions.
    cast_pattern = r"(\((?:(?:const\s+)?(?:u8|void)\s*\*|NativeFunc|bool8\s*\(\*\)\(void\))\))"
    already = len(re.findall(cast_pattern + r"\s*BRISK_DECODE_PACKED_PTR\(ScriptReadWord\(ctx\)\)", text))
    text, casts = re.subn(cast_pattern + r"\s*ScriptReadWord\(ctx\)",
        r"\1BRISK_DECODE_PACKED_PTR(ScriptReadWord(ctx))", text)
    if (already and casts) or max(already, casts) < 20:
        raise RuntimeError(f"Android event pointer reader mismatch (unpatched={casts}, patched={already})")
    text = re.sub(r"(\((?:const\s+)?u8\s*\*\))ctx->data\[0\]",
                  r"\1BRISK_DECODE_PACKED_PTR(ctx->data[0])", text)
    path.write_text(text)

    path = root / "src" / "script.c"
    path.write_text(patch_android_callnative_matcher(path.read_text()))

    path = root / "src" / "battle_anim.c"
    text = path.read_text()
    raw = "T2_READ_32(sBattleAnimScriptPtr)"
    tagged = "BRISK_DECODE_PACKED_PTR(T2_READ_32(sBattleAnimScriptPtr))"
    if tagged not in text:
        text = text.replace(raw, tagged)
    path.write_text(text)

    path = root / "src" / "battle_setup.c"
    text = path.read_text()
    text = replace_once(text,
        "    const uintptr_t low = (uintptr_t)NativeTrainerReadU32(src);",
        "#ifdef BRISK_ANDROID\n    return (u8 *)BRISK_DECODE_PACKED_PTR(NativeTrainerReadU32(src));\n#else\n"
        "    const uintptr_t low = (uintptr_t)NativeTrainerReadU32(src);",
        "Android trainer packed pointer")
    text = replace_once(text, "    return (u8 *)value;\n}\nstatic TrainerBattleParameter NativeDecode",
                        "    return (u8 *)value;\n#endif\n}\nstatic TrainerBattleParameter NativeDecode",
                        "Android trainer pointer fallback")
    path.write_text(text)

    # Music player counts are numeric linker constants in the non-PIE port.
    # An Android shared object must not derive these numbers from GOT pointers.
    path = root / "include" / "gba" / "m4a_internal.h"
    text = path.read_text()
    text = replace_once(text, "#define NUM_MUSIC_PLAYERS ((u16)gNumMusicPlayers)\n#define MAX_LINES ((u32)gMaxLines)",
        "#ifdef BRISK_ANDROID\n#define NUM_MUSIC_PLAYERS 4\n#define MAX_LINES 0\n#else\n"
        "#define NUM_MUSIC_PLAYERS ((u16)gNumMusicPlayers)\n#define MAX_LINES ((u32)gMaxLines)\n#endif",
        "Android music counts")
    path.write_text(text)

    path = root / "src" / "pokemon_animation.c"
    path.write_text(patch_android_mon_animation(path.read_text()))

    path = root / "src" / "overworld.c"
    text = patch_android_saved_object_scripts(path.read_text())
    text = patch_android_truck_save_layout(text)
    path.write_text(patch_android_cold_truck_resume(text))

    path = root / "src" / "task.c"
    path.write_text(patch_android_task_followup(path.read_text()))

    path = root / "src" / "field_door.c"
    path.write_text(patch_android_door_animation(path.read_text()))

    print("Installed Brisk Android callbacks, ARM64 jumps and ASLR-safe packed script pointers.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    patch(args.source)
