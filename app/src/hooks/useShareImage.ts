import * as Sharing from 'expo-sharing';
import { useRef, useState } from 'react';
import { Alert, View } from 'react-native';
import { captureRef } from 'react-native-view-shot';

// [이미지로 공유] (02-ux.md S11·S13, 09-privacy.md): 화면의 한 부분을 PNG 그림 파일로 캡처해 Android 공유창에 넘긴다.
// 사진 주소(URL)는 보내지 않고 캡처한 그림만 보낸다. 공유 문구·워터마크는 붙이지 않는다.
// 캡처할 View에는 collapsable={false}를 준다(Android가 그리지 않는 View로 합쳐 버리지 않게).
// ready: 캡처할 사진을 모두 불러온 뒤에만 true로 준다(사진이 뜨기 전에 캡처하면 빈칸이 들어간 그림이 만들어진다).
export function useShareImage(dialogTitle: string, ready = true) {
  const ref = useRef<React.ComponentRef<typeof View>>(null);
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);

  const share = async () => {
    if (!ready || busyRef.current || !ref.current) return;
    busyRef.current = true;
    setBusy(true);
    try {
      if (!(await Sharing.isAvailableAsync())) {
        Alert.alert('공유할 수 없어요', '이 기기에서는 공유창을 열 수 없어요.');
        return;
      }
      const uri = await captureRef(ref, { format: 'png', quality: 1, result: 'tmpfile' });
      await Sharing.shareAsync(uri, { mimeType: 'image/png', dialogTitle });
    } catch {
      // 그림을 만들지 못했거나 공유창을 열지 못했을 때
      Alert.alert('공유하지 못했어요', '잠시 뒤에 다시 시도해 주세요.');
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  };

  return { ref, share, busy, disabled: busy || !ready };
}
