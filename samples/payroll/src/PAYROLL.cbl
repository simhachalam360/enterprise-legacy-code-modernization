       IDENTIFICATION DIVISION.
       PROGRAM-ID. PAYROLL.
      * Calculates the monthly pay of each employee.
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT EMPLOYEE-FILE ASSIGN TO EMPFILE
               ORGANIZATION IS LINE SEQUENTIAL.
           SELECT PAYMENT-FILE ASSIGN TO PAYFILE
               ORGANIZATION IS LINE SEQUENTIAL.
       DATA DIVISION.
       FILE SECTION.
       FD  EMPLOYEE-FILE.
           COPY EMPREC.
       FD  PAYMENT-FILE.
       01  PAYMENT-RECORD.
           05  PAY-EMP-ID          PIC 9(6).
           05  PAY-NET             PIC 9(7)V99.
       WORKING-STORAGE SECTION.
       01  WS-END-OF-FILE          PIC X VALUE "N".
       01  WS-GROSS                PIC 9(7)V99.
       01  WS-TAX                  PIC 9(7)V99.
       PROCEDURE DIVISION.
       MAIN-PARA.
           OPEN INPUT EMPLOYEE-FILE OUTPUT PAYMENT-FILE
           PERFORM READ-EMPLOYEE
           PERFORM PROCESS-EMPLOYEE UNTIL WS-END-OF-FILE = "Y"
           CLOSE EMPLOYEE-FILE PAYMENT-FILE
           STOP RUN.
       READ-EMPLOYEE.
           READ EMPLOYEE-FILE
               AT END MOVE "Y" TO WS-END-OF-FILE
           END-READ.
       PROCESS-EMPLOYEE.
           COMPUTE WS-GROSS = EMP-HOURS * EMP-RATE
      * Hours above 160 are paid at one and a half times the rate.
           IF EMP-HOURS > 160
               COMPUTE WS-GROSS = 160 * EMP-RATE
                   + (EMP-HOURS - 160) * EMP-RATE * 1.5
           END-IF
           CALL "TAXCALC" USING WS-GROSS WS-TAX
           MOVE EMP-ID TO PAY-EMP-ID
           COMPUTE PAY-NET = WS-GROSS - WS-TAX
           WRITE PAYMENT-RECORD
           PERFORM READ-EMPLOYEE.
