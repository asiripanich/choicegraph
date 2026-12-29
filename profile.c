#include <ApplicationServices/ApplicationServices.h>
#include <ColorSync/ColorSync.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
static void show(const char *when) {
    CGDirectDisplayID all[8]; uint32_t n = 0; CGGetOnlineDisplayList(8, all, &n);
    for (uint32_t i = 0; i < n; i++) {
        CGColorSpaceRef s = CGDisplayCopyColorSpace(all[i]); CFStringRef d = CFCopyDescription(s); char b[600] = "";
        CFStringGetCString(d, b, sizeof b, kCFStringEncodingUTF8);
        printf("TRIAL %s: display %u of %u, main %d, vendor %u, %s\n", when, i + 1, n, all[i] == CGMainDisplayID(), CGDisplayVendorNumber(all[i]), b);
    }
}
int main(int argc, char **argv) {
    show("before");
    if (argc < 2) return 0;
    CFURLRef url = CFURLCreateFromFileSystemRepresentation(NULL, (const UInt8 *)argv[1], strlen(argv[1]), false);
    const void *keys[] = {kColorSyncDeviceDefaultProfileID, kColorSyncProfileUserScope}, *values[] = {url, kCFPreferencesCurrentUser};
    CFDictionaryRef how = CFDictionaryCreate(NULL, keys, values, 2, &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
    printf("TRIAL set %s: %d\n", argv[1], ColorSyncDeviceSetCustomProfiles(kColorSyncDisplayDeviceClass, CGDisplayCreateUUIDFromDisplayID(CGMainDisplayID()), how));
    sleep(3); show("after");
    return 0;
}
