package com.briskemerald.briskdex;

import android.os.Bundle;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {
    @Override
    public void onCreate(Bundle savedInstanceState) {
        registerPlugin(SaveFilePickerPlugin.class);
        registerPlugin(BriskAppUpdaterPlugin.class);
        registerPlugin(BriskNativeGamePlugin.class);
        super.onCreate(savedInstanceState);
        BriskCrashReports.onAppOpen(this);
    }
    @Override
    public void onResume() {
        super.onResume();
        BriskCrashReports.sendPending(this);
    }

}
