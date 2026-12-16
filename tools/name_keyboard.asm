; BG3 starts at VRAM word $6000. Keyboard graphics go between the
; shared font and title tiles and the editable name's tile buffers.

keyboard_attributes:
  cmp #$00 : beq .blank
  lda #$21 : bra .write
.blank
  lda #$20
.write
  sta $7f67e0,x
  rtl

show_keyboard:
  ; The default name is prefilled, so the cursor starts past position zero.
  lda #$40 : sta $7f681c
  jsr draw_keyboard_page
  lda #$00 : rtl

keyboard_input:
  ; $8f contains newly pressed buttons. Select toggles manual case.
  ; The name renderer only uses bit 0 of $7f681c to select its buffer.
  ; Bit 6 tracks lowercase and bit 7 locks the manually selected case.
  lda $8f : bit #$20 : beq .automatic
  lda $7f681c : eor #$40 : ora #$80 : bra .refresh
.automatic
  lda $7f681c : bmi .done
  lda $7f67e3 : beq .want_uppercase
  lda $7f681c : bit #$40 : bne .done
  bra .toggle
.want_uppercase
  lda $7f681c : bit #$40 : beq .done
.toggle
  eor #$40
.refresh
  sta $7f681c
  jsr draw_keyboard_page
.done
  lda $8e : sta $17 : rtl

draw_keyboard_page:
  php : rep #$30 : pha : phx : sep #$20
  lda #$01 : sta $004200
- lda $004212 : bmi -
- lda $004212 : bpl -
  ldx.w #keyboard_russian
  lda $7f681c : bit #$40 : beq +
  ldx.w #keyboard_lowercase
+
  jsr upload_keyboard
  lda $d3 : sta $004200
  rep #$30 : plx : pla : plp : rts

upload_keyboard:
  lda #$80 : sta $002115
  lda.b #!keyboard_vram : sta $002116
  lda.b #!keyboard_vram>>8 : sta $002117
  lda #$01 : sta $004300
  lda #$18 : sta $004301
  rep #$20
  txa : sta $004302
  lda.w #!keyboard_bytes : sta $004305
  sep #$20
  phk : pla : sta $004304
  lda #$01 : sta $00420b
  rts

convert_card_class:
  lda [$02] : cmp #!fixed_class_cyrillic : beq .russian
  jml $01fb8a
.russian
  inc $02 : bne +
  inc $03
+ jsl convert_russian_name
  ; The card builder appends further commands after the class terminator.
  inc $08 : bne +
  inc $09
+ rtl

; Convert both letters and symbols to their dialogue font codes.
convert_russian_name:
  php : sep #$20 : pha
.next
  lda [$02]
  cmp #$ff : beq .end
  cmp #$20 : beq .space
  cmp #$50 : bcc .symbol
  clc : adc #$50 : bra .write
.symbol
  clc : adc #!symbol_dialogue_offset : bra .write
.space
  lda #$5c
.write
  sta [$08]
  inc $08 : bne +
  inc $09
+ inc $02 : bne .next
  inc $03 : bra .next
.end
  lda #$00 : sta [$08]
  pla : plp : rtl

keyboard_russian:
  incbin build/keyboard-ru.bin

keyboard_lowercase:
  incbin build/keyboard-ru-lower.bin
