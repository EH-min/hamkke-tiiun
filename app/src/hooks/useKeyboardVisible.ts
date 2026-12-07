import { useEffect, useState } from 'react';
import { Keyboard } from 'react-native';

/** 소프트 키보드가 올라와 있는지. 입력 화면에서 키보드가 올라오면 위쪽 안내를 줄여 입력칸이 보이게 할 때 쓴다. */
export function useKeyboardVisible(): boolean {
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const show = Keyboard.addListener('keyboardDidShow', () => setVisible(true));
    const hide = Keyboard.addListener('keyboardDidHide', () => setVisible(false));
    return () => {
      show.remove();
      hide.remove();
    };
  }, []);
  return visible;
}
