/* Brisk's Capacitor activity uses SDL's native audio device without SDL Java.
 * Keep sound enabled; only replace the JNI-only thread priority callback.
 */
#include "SDL_thread.h"

void __wrap_Android_JNI_AudioSetThreadPriority(int iscapture, int device_id)
{
    (void)device_id;
    (void)SDL_SetThreadPriority(iscapture ? SDL_THREAD_PRIORITY_HIGH
                                        : SDL_THREAD_PRIORITY_TIME_CRITICAL);
}
