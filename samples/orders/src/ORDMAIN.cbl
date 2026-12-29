       IDENTIFICATION DIVISION.
       PROGRAM-ID. ORDMAIN.
      * Reads new orders, prices them and stores the result.
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT ORDER-FILE ASSIGN TO ORDIN.
           SELECT REJECT-FILE ASSIGN TO ORDREJ.
       DATA DIVISION.
       FILE SECTION.
       FD  ORDER-FILE.
           COPY ORDREC.
       FD  REJECT-FILE.
       01  REJECT-RECORD           PIC X(80).
       WORKING-STORAGE SECTION.
           COPY ORDCOMM.
           EXEC SQL INCLUDE SQLCA END-EXEC.
       01  WS-DONE                 PIC X VALUE "N".
       01  WS-HANDLER              PIC X(8).
       PROCEDURE DIVISION.
       0000-MAIN.
           OPEN INPUT ORDER-FILE OUTPUT REJECT-FILE
           PERFORM 1000-READ-ORDER
           PERFORM 2000-HANDLE-ORDER THRU 2000-EXIT
               UNTIL WS-DONE = "Y"
           PERFORM 9000-CLOSE
           GOBACK.
       1000-READ-ORDER.
           READ ORDER-FILE
               AT END MOVE "Y" TO WS-DONE
           END-READ.
       2000-HANDLE-ORDER.
           CALL "CUSTCHK" USING OC-CUSTOMER OC-STATUS
      * CALL "OLDCHK" was removed in 1998.
           IF OC-STATUS NOT = "OK"
               MOVE ORD-ID TO REJECT-RECORD
               WRITE REJECT-RECORD
               PERFORM 1000-READ-ORDER
               GO TO 2000-EXIT
           END-IF
           CALL "ORDPRICE" USING OC-ITEM OC-QUANTITY OC-AMOUNT
           PERFORM 3000-SAVE-ORDER
           MOVE "ORDMAIL" TO WS-HANDLER
           CALL WS-HANDLER USING OC-CUSTOMER
           PERFORM 1000-READ-ORDER.
       2000-EXIT.
           EXIT.
       3000-SAVE-ORDER.
           EXEC SQL
               INSERT INTO ORDERS (ORDER_ID, CUSTOMER_ID, AMOUNT)
               VALUES (:ORD-ID, :OC-CUSTOMER, :OC-AMOUNT)
           END-EXEC
           EXEC SQL
               UPDATE CUSTOMER
               SET LAST_ORDER = :ORD-ID
               WHERE CUSTOMER_ID = :OC-CUSTOMER
           END-EXEC.
       9000-CLOSE.
           CLOSE ORDER-FILE REJECT-FILE.
