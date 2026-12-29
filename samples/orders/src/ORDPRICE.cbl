       IDENTIFICATION DIVISION.
       PROGRAM-ID. ORDPRICE.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
           EXEC SQL INCLUDE SQLCA END-EXEC.
       01  WS-PRICE                PIC 9(5)V99.
       LINKAGE SECTION.
       01  LK-ITEM                 PIC X(10).
       01  LK-QUANTITY             PIC 9(5).
       01  LK-AMOUNT               PIC 9(7)V99.
       PROCEDURE DIVISION USING LK-ITEM LK-QUANTITY LK-AMOUNT.
       FIND-PRICE.
           EXEC SQL
               SELECT PRICE INTO :WS-PRICE
               FROM ITEM_PRICE
               WHERE ITEM_ID = :LK-ITEM
           END-EXEC
           IF SQLCODE NOT = 0
               MOVE 0 TO WS-PRICE
           END-IF
           PERFORM APPLY-DISCOUNT
           GOBACK.
       APPLY-DISCOUNT.
      * Large orders are cheaper.
           COMPUTE LK-AMOUNT = LK-QUANTITY * WS-PRICE
           IF LK-QUANTITY > 100
               CALL "DISCOUNT" USING LK-ITEM LK-AMOUNT
           END-IF.
