import { StyleSheet, Text } from 'react-native';
import { colors, fonts } from '@/config/theme';
import { useRun } from '@/hooks/useRun';
import { setAccountNotice } from '@/services/accountNotice';
import { deleteAccount } from '@/services/api';
import { signOut } from '@/services/auth';
import { getFirebaseAuth } from '@/services/firebase';
import { Button } from './Button';
import { BottomSheet, SheetTitle } from './RecordParts';

// S12 "계정과 데이터 삭제" 확인 시트. 마이 탭과, 첫 재배를 시작하기 전(마이에 들어갈 수 없을 때)의 재배 시작 화면이 같이 쓴다.
// 요청이 접수되면 서버가 Auth 계정을 바로 지우므로, 접수 안내("삭제 요청을 받았어요")는 로그아웃한 뒤 로그인 화면에서 보여 준다.
export function DeleteAccountSheet({ visible, uid, onClose }: { visible: boolean; uid?: string; onClose: () => void }) {
  const del = useRun();
  return (
    <BottomSheet visible={visible} onClose={() => !del.busy && onClose()} bottom={24}>
      <SheetTitle title={'계정과 데이터를\n삭제할까요?'} onClose={del.busy ? undefined : onClose} />
      <Text style={styles.sub}>{'계정과 함께 아이 사진, 일기, 재배 기록,\n앨범이 삭제돼요.'}</Text>
      <Text style={styles.warn}>삭제한 기록은 복구할 수 없어요.</Text>
      {!!del.error && <Text style={styles.error}>{del.error}</Text>}
      <Button
        label="계정과 데이터 삭제"
        variant="danger"
        loading={del.busy}
        loadingLabel="요청하는 중…"
        onPress={() =>
          del.run(async () => {
            // 확인 시트가 연결된 계정(uid)과 요청을 보낼 계정이 같을 때만 보낸다. 다르면 요청 전에 막는다.
            if (!uid) throw new Error('no-uid');
            await deleteAccount(uid);
            // 응답을 기다리는 사이 다른 계정으로 로그인했다면 그 계정의 안내·세션은 건드리지 않는다.
            // (서버가 이미 계정을 지워 로그아웃된 상태(currentUser 없음)나 같은 계정일 때만 정리한다.)
            const current = getFirebaseAuth()?.currentUser?.uid;
            if (current && current !== uid) return;
            // 접수 뒤의 정리(안내 기록, 로그아웃)는 화면이 이미 닫혔어도 실행돼야 해서 mounted를 따지는 after가 아니라 요청 안에서 한다.
            setAccountNotice('deletion-requested');
            await signOut().catch(() => {}); // 서버가 이미 계정을 지웠으니 로그아웃 실패는 접수 실패가 아니다
          })
        }
      />
      <Button label="취소" variant="secondary" disabled={del.busy} onPress={onClose} />
    </BottomSheet>
  );
}

const styles = StyleSheet.create({
  sub: { fontFamily: fonts.regular, fontSize: 14, lineHeight: 21, color: colors.textSub },
  warn: { fontFamily: fonts.semibold, fontSize: 13, lineHeight: 19, color: colors.tomatoText },
  error: { fontFamily: fonts.regular, fontSize: 13, lineHeight: 19, color: colors.tomatoText },
});
