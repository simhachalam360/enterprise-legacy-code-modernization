       IDENTIFICATION DIVISION.
       PROGRAM-ID. TAXCALC.
       DATA DIVISION.
       LINKAGE SECTION.
       01  LK-GROSS                PIC 9(7)V99.
       01  LK-TAX                  PIC 9(7)V99.
       PROCEDURE DIVISION USING LK-GROSS LK-TAX.
       MAIN-PARA.
      * The first 1000 are free of tax.
           IF LK-GROSS <= 1000
               MOVE 0 TO LK-TAX
           ELSE
               COMPUTE LK-TAX ROUNDED = (LK-GROSS - 1000) * 0.20
           END-IF
           GOBACK.
