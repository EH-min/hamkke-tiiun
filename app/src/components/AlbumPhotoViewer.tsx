import { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, FlatList, Image, Modal, Pressable, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { colors, fonts } from '@/config/theme';
import { useAlbumUrls } from '@/hooks/useAlbumUrls';
import { formatMonthDay } from '@/services/kst';
import { viewerIndex, type ViewerPhoto } from '@/services/albumPhotos';

// 앨범 챕터의 사진을 전체 화면으로 옆으로 넘겨 본다. 열 때만 만들어져서 사진 주소도 그때 불러온다.
// 닫으면(✕, Android 뒤로 가기) 보던 책장 그대로 남는다.
// 본문과 주소 조회 상태를 공유한다. 여기서 다시 불러와 성공한 사진은 본문 후보로도 바로 쓰인다.
export function AlbumPhotoViewer({ photos, startPath, albumUrls, onTouchStart, onClose }: { photos: ViewerPhoto[]; startPath?: string; albumUrls: ReturnType<typeof useAlbumUrls>; onTouchStart: () => void; onClose: () => void }) {
  const { width } = useWindowDimensions();
  const insets = useSafeAreaInsets();
  const [start] = useState(() => Math.max(0, photos.findIndex((p) => p.path === startPath)));
  // 선택은 배열 번호가 아니라 사진 경로로 둔다. 기록이 나중에 도착하거나 다시 불러와 본문 대표 사진이 바뀌어도 보던 사진이 그대로다.
  // 보던 사진이 목록에서 빠지면(영구 실패·삭제) 마지막으로 본 자리에 머문다.
  const [current, setCurrent] = useState(() => ({ path: startPath ?? photos[0]?.path, index: start }));
  const index = viewerIndex(photos, current.path, current.index);
  const listKey = photos.map((p) => p.path).join('|');
  const { request, urls, failed, missing, broken, retry } = albumUrls;
  useEffect(() => {
    request([photos[index - 1]?.path, photos[index]?.path, photos[index + 1]?.path]);
  }, [request, photos, index]);
  const listRef = useRef<FlatList<ViewerPhoto>>(null);
  const shown = photos[index];
  // 목록이 바뀌면 보던 사진의 새 위치로 스크롤을 맞춘다. 빈 목록에서는 스크롤을 부르지 않는다(scrollToIndex가 예외를 던진다).
  const count = photos.length;
  useEffect(() => {
    if (count === 0) return;
    listRef.current?.scrollToIndex({ index, animated: false });
  }, [listKey, index, count]);
  // 열어 둔 사이 마지막 사진이 삭제되면(다른 기기 등) 뷰어를 닫고 같은 책장으로 돌아간다
  useEffect(() => {
    if (count === 0) onClose();
  }, [count, onClose]);
  if (count === 0) return null; // 닫히기 전 한 프레임에 "1 / 0"이 그려지지 않게 한다

  return (
    <Modal visible transparent animationType="fade" statusBarTranslucent onRequestClose={onClose}>
      <View style={styles.root} onTouchStart={onTouchStart} accessibilityViewIsModal>
        <FlatList
          ref={listRef}
          data={photos}
          initialNumToRender={1}
          windowSize={3}
          horizontal
          pagingEnabled
          showsHorizontalScrollIndicator={false}
          keyExtractor={(p) => p.path}
          initialScrollIndex={start}
          getItemLayout={(_, i) => ({ length: width, offset: width * i, index: i })}
          onMomentumScrollEnd={(e) => {
            const next = photos[Math.min(photos.length - 1, Math.max(0, Math.round(e.nativeEvent.contentOffset.x / width)))];
            if (next) setCurrent({ path: next.path, index: photos.indexOf(next) });
          }}
          renderItem={({ item, index: i }) => {
            const url = urls[item.path];
            const bad = failed[item.path];
            return (
              <View style={[styles.page, { width }]} accessibilityLabel={`사진 ${i + 1} / ${photos.length}`}>
                {bad ? (
                  <View style={styles.failBox}>
                    <Text style={styles.fail}>사진을 불러오지 못했어요</Text>
                    {/* 연결 문제 같은 일시 실패만 그 사진 한 장을 다시 시도한다(자동 재시도 없음). 삭제·권한 오류는 목록에서 빠진다 */}
                    {!missing[item.path] && (
                      <Pressable onPress={() => retry([item.path])} accessibilityRole="button" accessibilityLabel="이 사진 다시 불러오기" style={styles.retry}>
                        <Text style={styles.retryText}>다시 불러오기</Text>
                      </Pressable>
                    )}
                  </View>
                ) : url ? (
                  <Image source={{ uri: url }} fadeDuration={0} resizeMode="contain" onError={() => broken(item.path)} style={styles.image} accessibilityIgnoresInvertColors />
                ) : (
                  <ActivityIndicator color="#ffffff" />
                )}
              </View>
            );
          }}
        />
        <View pointerEvents="box-none" style={[styles.top, { paddingTop: insets.top + 8 }]}>
          <Text style={styles.count}>{`${index + 1} / ${photos.length}`}</Text>
          <Pressable onPress={onClose} accessibilityRole="button" accessibilityLabel="닫기" hitSlop={8} style={styles.close}>
            <View style={[styles.bar, { transform: [{ rotate: '45deg' }] }]} />
            <View style={[styles.bar, { transform: [{ rotate: '-45deg' }] }]} />
          </Pressable>
        </View>
        {!!shown?.date && (
          <View pointerEvents="none" style={[styles.bottom, { paddingBottom: insets.bottom + 20 }]}>
            <Text style={styles.date}>{formatMonthDay(shown.date)}</Text>
          </View>
        )}
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: '#0e1411' },
  page: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  image: { width: '100%', height: '100%' },
  failBox: { alignItems: 'center', gap: 12 },
  fail: { fontFamily: fonts.medium, fontSize: 15, lineHeight: 22, color: colors.line },
  retry: { minHeight: 44, paddingHorizontal: 20, borderRadius: 22, borderWidth: 1, borderColor: 'rgba(255,255,255,0.5)', alignItems: 'center', justifyContent: 'center' },
  retryText: { fontFamily: fonts.semibold, fontSize: 14, lineHeight: 20, color: '#ffffff' },
  top: { position: 'absolute', left: 0, right: 0, top: 0, paddingHorizontal: 20, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  count: { fontFamily: fonts.semibold, fontSize: 15, lineHeight: 22, color: '#ffffff' },
  close: { width: 44, height: 44, alignItems: 'center', justifyContent: 'center' },
  bar: { position: 'absolute', width: 22, height: 2, borderRadius: 1, backgroundColor: '#ffffff' },
  bottom: { position: 'absolute', left: 0, right: 0, bottom: 0, alignItems: 'center' },
  date: { fontFamily: fonts.semibold, fontSize: 15, lineHeight: 22, color: '#ffffff' },
});
