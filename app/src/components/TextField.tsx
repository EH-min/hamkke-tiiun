import { useState, type ComponentRef, type Ref } from 'react';
import { StyleSheet, Text, TextInput, View, type TextInputProps } from 'react-native';
import { colors, fonts, type } from '@/config/theme';

// Figma 입력/텍스트 입력 필드: 한 줄·여러 줄 × 기본·포커스·입력 완료·오류·비활성.
// 포커스는 직접 추적하고, 입력 완료는 기본과 같은 테두리라 따로 만들지 않는다.
type Props = Omit<TextInputProps, 'style' | 'editable'> & {
  label: string;
  required?: boolean;
  helper?: string;
  error?: string;
  disabled?: boolean;
  /** 입력칸 ref. 이름 칸에서 완료를 누르면 나이 칸으로 넘기는 것처럼 다음 칸으로 포커스를 옮길 때 쓴다. */
  inputRef?: Ref<ComponentRef<typeof TextInput>>;
};

export function TextField({ label, required, helper, error, disabled, multiline, onFocus, onBlur, inputRef, ...rest }: Props) {
  const [focused, setFocused] = useState(false);

  return (
    <View style={styles.root}>
      <View style={styles.labelRow}>
        <Text style={[type.fieldLabel, { color: colors.text }]}>{label}</Text>
        {required && <Text style={styles.required}>필수</Text>}
      </View>
      <TextInput
        {...rest}
        ref={inputRef}
        multiline={multiline}
        editable={!disabled}
        accessibilityLabel={label}
        placeholderTextColor={colors.textSub}
        onFocus={(e) => {
          setFocused(true);
          onFocus?.(e);
        }}
        onBlur={(e) => {
          setFocused(false);
          onBlur?.(e);
        }}
        style={[
          styles.input,
          type.fieldValue,
          multiline && styles.multiline,
          focused && styles.focused,
          !!error && styles.error,
          disabled && styles.disabled,
        ]}
      />
      {error ? (
        <Text style={[type.fieldHelper, { color: colors.tomatoText }]} accessibilityRole="alert">
          {error}
        </Text>
      ) : helper ? (
        <Text style={[type.fieldHelper, { color: colors.textSub }]}>{helper}</Text>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  root: { gap: 6 },
  labelRow: { flexWrap: 'wrap', flexDirection: 'row', alignItems: 'center', gap: 6 },
  required: { fontFamily: fonts.semibold, fontSize: 11, color: colors.textSub },
  input: {
    minHeight: 52,
    paddingHorizontal: 14,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: colors.gray500,
    backgroundColor: colors.raised,
    color: colors.text,
  },
  multiline: { height: 112, paddingVertical: 13, textAlignVertical: 'top' },
  focused: { borderWidth: 2, borderColor: colors.primaryPressed },
  error: { borderColor: colors.tomatoDot },
  disabled: { backgroundColor: colors.surface, borderColor: colors.line },
});
