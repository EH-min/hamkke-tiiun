import { useRouter } from 'expo-router';
import { useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { colors, fonts } from '@/config/theme';
import { useRun } from '@/hooks/useRun';
import { endCultivation } from '@/services/api';
import { Button } from './Button';
import { Chevron } from './Icon';
import { BottomSheet, SheetTitle } from './RecordParts';

// 옵션 시트에는 [다음 키트 추천받기]도 있다: 재배 중에도 추천만 받아 볼 수 있다(새 재배는 지금 재배를 마친 뒤에 시작한다).
// TODO(docs): [다음 키트 추천받기] 행은 시안에 없다(시안의 재배 옵션에는 재배 끝내기만 있다).
// S4 재배 옵션(Figma "S4 재배 옵션") → 확인(Figma "S4 수확 없이 재배 종료 확인") → POST /cultivations/{cid}/end.
// 종료되면 서버가 진행 중 재배 표시를 지워서, users 문서 구독이 홈을 "이번 재배를 마쳤어요"로 바꾼다. 이 시트는 그때 화면과 함께 사라진다.
// TODO(docs): 확인 문구의 "저장하지 않은 기록은 지워져요"는 시안에 없다. 서버가 종료 때 미저장 기록을 정리해서(04-api.md) 사용자에게 알린다.
export function EndCultivationSheet({ visible, cid, onClose }: { visible: boolean; cid: string; onClose: () => void }) {
  const router = useRouter();
  const [step, setStep] = useState<'options' | 'confirm'>('options');
  const end = useRun();
  // 닫혀 있는 동안은 첫 단계로 되돌려 둔다(다시 열면 옵션부터)
  if (!visible && step !== 'options') setStep('options');
  const close = () => !end.busy && onClose();

  return (
    <BottomSheet visible={visible} onClose={close} bottom={24}>
      {step === 'options' ? (
        <>
          <SheetTitle title="재배 옵션" onClose={onClose} />
          <Pressable
            onPress={() => {
              onClose();
              router.push('/kit-recommendation');
            }}
            accessibilityRole="button"
            accessibilityLabel="다음 키트 추천받기, 답변과 지금까지의 기록으로 다음에 키울 키트를 추천받아요"
            style={styles.option}
          >
            <View style={{ flex: 1 }}>
              <Text style={styles.optionName}>다음 키트 추천받기</Text>
              <Text style={styles.optionSub}>지금까지의 기록으로 다음에 키울 키트를 추천받아요.</Text>
            </View>
            <Chevron />
          </Pressable>
          <Pressable onPress={() => setStep('confirm')} accessibilityRole="button" accessibilityLabel="재배 끝내기, 수확 없이 이번 재배를 마쳐요" style={styles.option}>
            <View style={{ flex: 1 }}>
              <Text style={styles.optionName}>재배 끝내기</Text>
              <Text style={styles.optionSub}>수확 없이 이번 재배를 마쳐요.</Text>
            </View>
            <Chevron />
          </Pressable>
        </>
      ) : (
        <>
          <Text style={styles.title} accessibilityRole="header">
            이번 재배를 끝낼까요?
          </Text>
          <Text style={styles.body}>{'지금까지 저장한 사진과 일기는\n지난 재배에서 다시 볼 수 있어요.\n저장하지 않은 기록은 지워져요.'}</Text>
          {!!end.error && <Text style={styles.error}>{end.error}</Text>}
          <View style={styles.buttons}>
            <View style={{ flex: 116 }}>
              <Button label="취소" variant="secondary" disabled={end.busy} onPress={onClose} />
            </View>
            <View style={{ flex: 186 }}>
              <Button label="재배 끝내기" loading={end.busy} loadingLabel="끝내는 중…" onPress={() => end.run(() => endCultivation(cid), onClose)} />
            </View>
          </View>
        </>
      )}
    </BottomSheet>
  );
}

const styles = StyleSheet.create({
  option: { minHeight: 65, flexDirection: 'row', alignItems: 'center', gap: 10, paddingHorizontal: 13, paddingVertical: 9, borderRadius: 10, backgroundColor: colors.surface },
  optionName: { fontFamily: fonts.bold, fontSize: 16, lineHeight: 23, color: colors.text },
  optionSub: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 19, color: colors.textSub },
  title: { marginTop: 8, fontFamily: fonts.bold, fontSize: 21, lineHeight: 30, color: colors.text },
  body: { fontFamily: fonts.regular, fontSize: 15, lineHeight: 26, color: colors.textSub },
  error: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 19, color: colors.tomatoText },
  buttons: { flexDirection: 'row', gap: 10, marginTop: 8 },
});
