import type { ReactNode } from 'react';
import { KeyboardAvoidingView, StyleSheet } from 'react-native';

// 입력칸이 있는 화면의 본문(상단바·스크롤 영역·하단 버튼)을 감싼다. 키보드가 올라오면 키보드와 겹친 만큼만 아래를 비워서
// 입력칸과 하단 버튼이 가려지지 않게 한다. SafeAreaView 안쪽에 둔다.
// 안드로이드는 edge-to-edge(android/gradle.properties의 edgeToEdgeEnabled)라서 windowSoftInputMode의 adjustResize만으로는 창이 줄지 않는 기기가 있다.
// KeyboardAvoidingView는 키보드와 실제로 겹친 만큼만 비우므로, 창이 이미 줄어든 기기에서는 더 비우지 않는다.
export function KeyboardAvoid({ children }: { children: ReactNode }) {
  return (
    <KeyboardAvoidingView style={styles.root} behavior="padding">
      {children}
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1 },
});
