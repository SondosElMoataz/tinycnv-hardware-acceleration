package tinycnv_pkg;
    // Bit widths for individual values.
    localparam int INPUT_WIDTH  = 8;
    localparam int ACT_WIDTH    = 4;
    localparam int WEIGHT_WIDTH = 4;
    localparam int ACC_WIDTH    = 32;
    localparam int LOGIT_WIDTH  = 32;

    // Shared tensor element types.
    typedef logic        [INPUT_WIDTH-1:0]  input_t;
    typedef logic        [ACT_WIDTH-1:0]    activation_t;
    typedef logic signed [WEIGHT_WIDTH-1:0] weight_t;
    typedef logic signed [ACC_WIDTH-1:0]    psum_t;
    typedef logic signed [LOGIT_WIDTH-1:0]  logit_t;

    typedef enum logic [2:0] {
        CONV1, CONV2, CONV3, FC1, FC2
    } layer_t;
endpackage
