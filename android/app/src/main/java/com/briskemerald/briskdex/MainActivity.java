package com.briskemerald.briskdex;

import android.content.Context;
import android.hardware.input.InputManager;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.SparseIntArray;
import android.view.InputDevice;
import android.view.KeyEvent;
import android.view.MotionEvent;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity implements InputManager.InputDeviceListener {
    private final SparseIntArray padKeys = new SparseIntArray();
    private final SparseIntArray padMotion = new SparseIntArray();
    private InputManager inputManager;
    private int lastMask = -1;
    private boolean lastConnected;

    @Override
    public void onCreate(Bundle savedInstanceState) {
        registerPlugin(SaveFilePickerPlugin.class);
        registerPlugin(BriskAppUpdaterPlugin.class);
        registerPlugin(BriskNativeGamePlugin.class);
        super.onCreate(savedInstanceState);
        BriskCrashReports.onAppOpen(this);
        inputManager = (InputManager) getSystemService(Context.INPUT_SERVICE);
        if (inputManager != null) inputManager.registerInputDeviceListener(this, new Handler(Looper.getMainLooper()));
    }

    private static int standardButton(int key) {
        switch (key) {
            case KeyEvent.KEYCODE_BUTTON_A: return 0;
            case KeyEvent.KEYCODE_BUTTON_B: return 1;
            case KeyEvent.KEYCODE_BUTTON_X: return 2;
            case KeyEvent.KEYCODE_BUTTON_Y: return 3;
            case KeyEvent.KEYCODE_BUTTON_L1: return 4;
            case KeyEvent.KEYCODE_BUTTON_R1: return 5;
            case KeyEvent.KEYCODE_BUTTON_L2: return 6;
            case KeyEvent.KEYCODE_BUTTON_R2: return 7;
            case KeyEvent.KEYCODE_BUTTON_SELECT: return 8;
            case KeyEvent.KEYCODE_BUTTON_START: return 9;
            case KeyEvent.KEYCODE_BUTTON_THUMBL: return 10;
            case KeyEvent.KEYCODE_BUTTON_THUMBR: return 11;
            case KeyEvent.KEYCODE_DPAD_UP: return 12;
            case KeyEvent.KEYCODE_DPAD_DOWN: return 13;
            case KeyEvent.KEYCODE_DPAD_LEFT: return 14;
            case KeyEvent.KEYCODE_DPAD_RIGHT: return 15;
            case KeyEvent.KEYCODE_BUTTON_MODE: return 16;
            default: return -1;
        }
    }

    private boolean controllerEvent(InputDevice device, int source) {
        return device != null
            && (device.supportsSource(InputDevice.SOURCE_GAMEPAD) || device.supportsSource(InputDevice.SOURCE_JOYSTICK))
            && ((source & InputDevice.SOURCE_GAMEPAD) == InputDevice.SOURCE_GAMEPAD
                || (source & InputDevice.SOURCE_JOYSTICK) == InputDevice.SOURCE_JOYSTICK
                || (source & InputDevice.SOURCE_DPAD) == InputDevice.SOURCE_DPAD);
    }

    @Override
    public boolean dispatchKeyEvent(KeyEvent event) {
        int button = standardButton(event.getKeyCode());
        int action = event.getAction();
        if (button >= 0 && controllerEvent(event.getDevice(), event.getSource()) && hasWindowFocus()
                && (action == KeyEvent.ACTION_DOWN || action == KeyEvent.ACTION_UP)) {
            int id = event.getDeviceId();
            int bit = 1 << button;
            int previous = padKeys.get(id);
            padKeys.put(id, action == KeyEvent.ACTION_DOWN ? previous | bit : previous & ~bit);
            sendControllerState();
        }
        // Keep Android/WebView navigation available outside the game tab.
        return super.dispatchKeyEvent(event);
    }

    private float centeredAxis(MotionEvent event, int axis) {
        InputDevice device = event.getDevice();
        InputDevice.MotionRange range = device.getMotionRange(axis, event.getSource());
        if (range == null) return 0f;
        float value = event.getAxisValue(axis);
        return Math.abs(value) > Math.max(range.getFlat(), .35f) ? value : 0f;
    }

    @Override
    public boolean dispatchGenericMotionEvent(MotionEvent event) {
        if (event.getActionMasked() == MotionEvent.ACTION_MOVE && hasWindowFocus()
                && event.isFromSource(InputDevice.SOURCE_JOYSTICK) && controllerEvent(event.getDevice(), event.getSource())) {
            float hatX = centeredAxis(event, MotionEvent.AXIS_HAT_X);
            float hatY = centeredAxis(event, MotionEvent.AXIS_HAT_Y);
            float stickX = centeredAxis(event, MotionEvent.AXIS_X);
            float stickY = centeredAxis(event, MotionEvent.AXIS_Y);
            int hat = hatX != 0f || hatY != 0f ? directionMask(hatX, hatY) : directionMask(stickX, stickY);
            if (hat != 0 || padMotion.indexOfKey(event.getDeviceId()) >= 0) {
                padMotion.put(event.getDeviceId(), hat);
                sendControllerState();
            }
        }
        return super.dispatchGenericMotionEvent(event);
    }

    private static int directionMask(float x, float y) {
        return (x < 0f ? 1 << 14 : x > 0f ? 1 << 15 : 0)
            | (y < 0f ? 1 << 12 : y > 0f ? 1 << 13 : 0);
    }

    private void sendControllerState() {
        boolean connected = padKeys.size() != 0 || padMotion.size() != 0;
        int mask = 0;
        for (int i = 0; i < padKeys.size(); i++) mask |= padKeys.valueAt(i);
        for (int i = 0; i < padMotion.size(); i++) mask |= padMotion.valueAt(i);
        if (mask == lastMask && connected == lastConnected) return;
        if (getBridge() == null || getBridge().getWebView() == null) return;
        lastMask = mask;
        lastConnected = connected;
        getBridge().getWebView().evaluateJavascript(
            "window.dispatchEvent(new CustomEvent('brisk-android-controller',{detail:{connected:"
                + connected + ",buttons:" + mask + "}}));", null);
    }

    @Override
    public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (!focused) {
            padKeys.clear();
            padMotion.clear();
            sendControllerState();
        }
    }

    @Override public void onInputDeviceAdded(int deviceId) {}
    @Override public void onInputDeviceChanged(int deviceId) { onInputDeviceRemoved(deviceId); }
    @Override public void onInputDeviceRemoved(int deviceId) {
        padKeys.delete(deviceId);
        padMotion.delete(deviceId);
        sendControllerState();
    }

    @Override
    public void onDestroy() {
        if (inputManager != null) inputManager.unregisterInputDeviceListener(this);
        super.onDestroy();
    }
}
